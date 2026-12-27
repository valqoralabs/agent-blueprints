"""Cloud document & spreadsheet connectors (SharePoint, OneDrive, Google Drive) over HTTPX."""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES_PER_SYNC = 50
SUPPORTED_SYNC_EXTS = frozenset(
    {".pdf", ".docx", ".csv", ".xlsx", ".parquet", ".md", ".markdown", ".txt", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
)
GDRIVE_EXPORT_MIMES = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
}


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _ingest_bytes(sources_store: Any, filename: str, raw_bytes: bytes, category: str) -> Dict[str, Any]:
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        return sources_store.ingest_csv(filename, raw_bytes)
    if ext == ".xlsx":
        return sources_store.ingest_xlsx(filename, raw_bytes)
    if ext == ".parquet":
        return sources_store.ingest_parquet(filename, raw_bytes)
    return sources_store.ingest_document(filename, raw_bytes, category=category)


def _ms_graph_access_token(http_client: Optional[httpx.Client] = None) -> str:
    direct = (os.getenv("MS_GRAPH_ACCESS_TOKEN") or "").strip()
    if direct:
        return direct
    tenant = (os.getenv("MS_GRAPH_TENANT_ID") or "").strip()
    client_id = (os.getenv("MS_GRAPH_CLIENT_ID") or "").strip()
    secret = (os.getenv("MS_GRAPH_CLIENT_SECRET") or "").strip()
    if not (tenant and client_id and secret):
        raise ValueError("Missing Microsoft Graph credentials (MS_GRAPH_ACCESS_TOKEN or TENANT_ID/CLIENT_ID/CLIENT_SECRET).")
    token_url = f"https://login.microsoftonline.com/{urllib.parse.quote(tenant, safe='')}/oauth2/v2.0/token"
    data = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": secret,
        "scope": "https://graph.microsoft.com/.default",
    }
    if http_client is not None:
        resp = http_client.post(token_url, data=data, timeout=15.0)
        resp.raise_for_status()
        return str(resp.json()["access_token"])
    with httpx.Client(timeout=15.0) as client:
        resp = client.post(token_url, data=data)
        resp.raise_for_status()
        return str(resp.json()["access_token"])


def _has_ms_graph_creds() -> bool:
    if (os.getenv("MS_GRAPH_ACCESS_TOKEN") or "").strip():
        return True
    return all(
        (os.getenv(k) or "").strip()
        for k in ("MS_GRAPH_TENANT_ID", "MS_GRAPH_CLIENT_ID", "MS_GRAPH_CLIENT_SECRET")
    )


def _gdrive_access_token(http_client: Optional[httpx.Client] = None) -> str:
    direct = (os.getenv("GDRIVE_ACCESS_TOKEN") or "").strip()
    if direct:
        return direct
    cid = (os.getenv("GDRIVE_CLIENT_ID") or "").strip()
    csec = (os.getenv("GDRIVE_CLIENT_SECRET") or "").strip()
    rtok = (os.getenv("GDRIVE_REFRESH_TOKEN") or "").strip()
    if cid and csec and rtok:
        token_url = "https://oauth2.googleapis.com/token"
        data = {
            "grant_type": "refresh_token",
            "client_id": cid,
            "client_secret": csec,
            "refresh_token": rtok,
        }
        if http_client is not None:
            resp = http_client.post(token_url, data=data, timeout=15.0)
            resp.raise_for_status()
            return str(resp.json()["access_token"])
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(token_url, data=data)
            resp.raise_for_status()
            return str(resp.json()["access_token"])
    sa_json = (os.getenv("GDRIVE_CREDENTIALS_JSON") or "").strip()
    if sa_json:
        from google.auth.transport.requests import Request  # type: ignore
        from google.oauth2 import service_account  # type: ignore

        info = json.loads(sa_json)
        creds = service_account.Credentials.from_service_account_info(
            info,
            scopes=["https://www.googleapis.com/auth/drive.readonly"],
        )
        creds.refresh(Request())
        return str(creds.token)
    raise ValueError(
        "Missing Google Drive credentials (GDRIVE_ACCESS_TOKEN, OAuth refresh token, or GDRIVE_CREDENTIALS_JSON)."
    )


def _has_gdrive_creds() -> bool:
    if (os.getenv("GDRIVE_ACCESS_TOKEN") or "").strip():
        return True
    if all((os.getenv(k) or "").strip() for k in ("GDRIVE_CLIENT_ID", "GDRIVE_CLIENT_SECRET", "GDRIVE_REFRESH_TOKEN")):
        return True
    return bool((os.getenv("GDRIVE_CREDENTIALS_JSON") or "").strip())


class SharePointConnector:
    id = "sharepoint"
    label = "SharePoint"

    def is_configured(self) -> bool:
        return bool((os.getenv("SHAREPOINT_SITE_ID") or "").strip()) and _has_ms_graph_creds()

    def sync(self, sources_store: Any, *, force: bool = False, http_client: Optional[httpx.Client] = None) -> Dict[str, Any]:
        if not self.is_configured():
            raise ValueError("SharePoint requires SHAREPOINT_SITE_ID and MS Graph credentials.")
        site_id = (os.getenv("SHAREPOINT_SITE_ID") or "").strip()
        drive_id = (os.getenv("SHAREPOINT_DRIVE_ID") or "").strip()
        folder = (os.getenv("SHAREPOINT_FOLDER_PATH") or "").strip().strip("/")
        token = _ms_graph_access_token(http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}

        base = (
            f"https://graph.microsoft.com/v1.0/drives/{urllib.parse.quote(drive_id, safe='')}"
            if drive_id
            else f"https://graph.microsoft.com/v1.0/sites/{urllib.parse.quote(site_id, safe='')}/drive"
        )
        list_url = (
            f"{base}/root:/{urllib.parse.quote(folder, safe='/')}:/children"
            if folder
            else f"{base}/root/children"
        )
        existing_docs = {
            str(d.get("filename") or "").lower()
            for d in sources_store.list_documents()
        }
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        synced: List[str] = []
        skipped: List[str] = []
        try:
            resp = client.get(list_url, headers=headers)
            resp.raise_for_status()
            items = (resp.json() or {}).get("value") or []
            for item in items[:MAX_FILES_PER_SYNC]:
                if not isinstance(item, dict) or "file" not in item:
                    continue
                name = str(item.get("name") or "").strip()
                ext = Path(name).suffix.lower()
                if ext not in SUPPORTED_SYNC_EXTS:
                    continue
                if not force and ext not in (".csv", ".xlsx", ".parquet") and name.lower() in existing_docs:
                    skipped.append(name)
                    continue
                size = int(item.get("size") or 0)
                if size > MAX_FILE_BYTES:
                    skipped.append(name)
                    continue
                dl_url = item.get("@microsoft.graph.downloadUrl") or f"{base}/items/{item['id']}/content"
                dl_headers = {} if "@microsoft.graph.downloadUrl" in item else headers
                fresp = client.get(dl_url, headers=dl_headers)
                fresp.raise_for_status()
                _ingest_bytes(sources_store, name, fresp.content, category="sharepoint")
                synced.append(name)
        finally:
            if own_client:
                client.close()
        return {"provider": self.id, "files_synced": len(synced), "synced": synced, "skipped": skipped}


class OneDriveConnector:
    id = "onedrive"
    label = "OneDrive"

    def is_configured(self) -> bool:
        has_scope = any(
            (os.getenv(k) or "").strip()
            for k in ("ONEDRIVE_USER_ID", "ONEDRIVE_FOLDER_PATH", "ONEDRIVE_ENABLED")
        )
        return has_scope and _has_ms_graph_creds()

    def sync(self, sources_store: Any, *, force: bool = False, http_client: Optional[httpx.Client] = None) -> Dict[str, Any]:
        if not self.is_configured():
            raise ValueError("OneDrive requires ONEDRIVE_USER_ID (or ONEDRIVE_ENABLED=1) and MS Graph credentials.")
        user_id = (os.getenv("ONEDRIVE_USER_ID") or "").strip()
        folder = (os.getenv("ONEDRIVE_FOLDER_PATH") or "").strip().strip("/")
        token = _ms_graph_access_token(http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        base = (
            f"https://graph.microsoft.com/v1.0/users/{urllib.parse.quote(user_id, safe='')}/drive"
            if user_id
            else "https://graph.microsoft.com/v1.0/me/drive"
        )
        list_url = (
            f"{base}/root:/{urllib.parse.quote(folder, safe='/')}:/children"
            if folder
            else f"{base}/root/children"
        )
        existing_docs = {
            str(d.get("filename") or "").lower()
            for d in sources_store.list_documents()
        }
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        synced: List[str] = []
        skipped: List[str] = []
        try:
            resp = client.get(list_url, headers=headers)
            resp.raise_for_status()
            items = (resp.json() or {}).get("value") or []
            for item in items[:MAX_FILES_PER_SYNC]:
                if not isinstance(item, dict) or "file" not in item:
                    continue
                name = str(item.get("name") or "").strip()
                ext = Path(name).suffix.lower()
                if ext not in SUPPORTED_SYNC_EXTS:
                    continue
                if not force and ext not in (".csv", ".xlsx", ".parquet") and name.lower() in existing_docs:
                    skipped.append(name)
                    continue
                size = int(item.get("size") or 0)
                if size > MAX_FILE_BYTES:
                    skipped.append(name)
                    continue
                dl_url = item.get("@microsoft.graph.downloadUrl") or f"{base}/items/{item['id']}/content"
                dl_headers = {} if "@microsoft.graph.downloadUrl" in item else headers
                fresp = client.get(dl_url, headers=dl_headers)
                fresp.raise_for_status()
                _ingest_bytes(sources_store, name, fresp.content, category="onedrive")
                synced.append(name)
        finally:
            if own_client:
                client.close()
        return {"provider": self.id, "files_synced": len(synced), "synced": synced, "skipped": skipped}


class GoogleDriveConnector:
    id = "google_drive"
    label = "Google Drive"

    def is_configured(self) -> bool:
        return bool((os.getenv("GDRIVE_FOLDER_ID") or "").strip()) and _has_gdrive_creds()

    def sync(self, sources_store: Any, *, force: bool = False, http_client: Optional[httpx.Client] = None) -> Dict[str, Any]:
        if not self.is_configured():
            raise ValueError("Google Drive requires GDRIVE_FOLDER_ID and Google OAuth or service-account credentials.")
        folder_id = (os.getenv("GDRIVE_FOLDER_ID") or "").strip()
        token = _gdrive_access_token(http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        safe_folder = folder_id.replace("'", "")
        params = {
            "q": f"'{safe_folder}' in parents and trashed = false",
            "pageSize": str(MAX_FILES_PER_SYNC),
            "fields": "files(id,name,mimeType,size)",
        }
        existing_docs = {
            str(d.get("filename") or "").lower()
            for d in sources_store.list_documents()
        }
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        synced: List[str] = []
        skipped: List[str] = []
        try:
            resp = client.get("https://www.googleapis.com/drive/v3/files", params=params, headers=headers)
            resp.raise_for_status()
            files = (resp.json() or {}).get("files") or []
            for f in files[:MAX_FILES_PER_SYNC]:
                if not isinstance(f, dict):
                    continue
                fid = str(f.get("id") or "")
                raw_name = str(f.get("name") or "").strip()
                mime = str(f.get("mimeType") or "")
                if not fid or not raw_name:
                    continue
                if mime in GDRIVE_EXPORT_MIMES:
                    export_mime, export_ext = GDRIVE_EXPORT_MIMES[mime]
                    name = raw_name if raw_name.lower().endswith(export_ext) else f"{raw_name}{export_ext}"
                    ext = export_ext
                    if not force and ext not in (".xlsx",) and name.lower() in existing_docs:
                        skipped.append(name)
                        continue
                    fresp = client.get(
                        f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(fid, safe='')}/export",
                        params={"mimeType": export_mime},
                        headers=headers,
                    )
                    fresp.raise_for_status()
                    _ingest_bytes(sources_store, name, fresp.content, category="google_drive")
                    synced.append(name)
                else:
                    ext = Path(raw_name).suffix.lower()
                    if ext not in SUPPORTED_SYNC_EXTS:
                        continue
                    if not force and ext not in (".csv", ".xlsx", ".parquet") and raw_name.lower() in existing_docs:
                        skipped.append(raw_name)
                        continue
                    size = int(f.get("size") or 0)
                    if size > MAX_FILE_BYTES:
                        skipped.append(raw_name)
                        continue
                    fresp = client.get(
                        f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(fid, safe='')}",
                        params={"alt": "media"},
                        headers=headers,
                    )
                    fresp.raise_for_status()
                    _ingest_bytes(sources_store, raw_name, fresp.content, category="google_drive")
                    synced.append(raw_name)
        finally:
            if own_client:
                client.close()
        return {"provider": self.id, "files_synced": len(synced), "synced": synced, "skipped": skipped}


class CloudDriveManager:
    """Thread-safe registry & sync status tracker for SharePoint, OneDrive, and Google Drive."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connectors = {
            "sharepoint": SharePointConnector(),
            "onedrive": OneDriveConnector(),
            "google_drive": GoogleDriveConnector(),
        }
        self._state: Dict[str, Dict[str, Any]] = {
            cid: {"last_synced_at": "", "files_synced": 0, "last_error": ""}
            for cid in self._connectors
        }

    def status(self) -> List[Dict[str, Any]]:
        with self._lock:
            out: List[Dict[str, Any]] = []
            for cid, conn in self._connectors.items():
                st = self._state[cid]
                out.append(
                    {
                        "id": cid,
                        "label": conn.label,
                        "configured": conn.is_configured(),
                        "last_synced_at": st["last_synced_at"],
                        "files_synced": st["files_synced"],
                        "last_error": st["last_error"],
                    }
                )
            return out

    def sync(
        self,
        sources_store: Any,
        *,
        provider: str = "",
        force: bool = False,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        target_id = (provider or "").strip().lower()
        targets = (
            [(target_id, self._connectors[target_id])]
            if target_id and target_id in self._connectors
            else [(cid, c) for cid, c in self._connectors.items() if c.is_configured()]
        )
        if target_id and target_id not in self._connectors:
            raise ValueError(f"Unknown cloud drive provider '{target_id}'. Expected: sharepoint, onedrive, google_drive.")

        results: List[Dict[str, Any]] = []
        for cid, conn in targets:
            try:
                res = conn.sync(sources_store, force=force, http_client=http_client)
                with self._lock:
                    self._state[cid] = {
                        "last_synced_at": _utc_iso(),
                        "files_synced": int(res.get("files_synced") or 0),
                        "last_error": "",
                    }
                results.append({"status": "ok", **res})
            except Exception as exc:
                err_msg = str(exc)[:240]
                with self._lock:
                    self._state[cid]["last_error"] = err_msg
                results.append({"status": "error", "provider": cid, "error": err_msg, "files_synced": 0})
        return results


_CLOUD_MANAGER = CloudDriveManager()


def get_cloud_drive_manager() -> CloudDriveManager:
    return _CLOUD_MANAGER
