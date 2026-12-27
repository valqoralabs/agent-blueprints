"""Cloud document, spreadsheet & SharePoint List connectors over HTTPX."""

from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES_PER_SYNC = 50
MAX_LIST_ITEMS = 500
TABLE_EXTS = frozenset({".csv", ".xlsx", ".parquet"})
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
_SP_INTERNAL_FIELDS = frozenset(
    {
        "@odata.etag",
        "ContentType",
        "Attachments",
        "Edit",
        "LinkTitle",
        "LinkTitleNoMenu",
        "LinkFilename",
        "LinkFilenameNoMenu",
        "DocIcon",
        "ItemChildCount",
        "FolderChildCount",
        "_UIVersionString",
        "_ComplianceFlags",
        "_ComplianceTag",
        "_ComplianceTagWrittenTime",
        "_ComplianceTagUserId",
        "AuthorLookupId",
        "EditorLookupId",
        "AppAuthorLookupId",
        "AppEditorLookupId",
    }
)
_SP_HIDDEN_TEMPLATES = frozenset(
    {
        "webPageLibrary",
        "catalog",
        "listTemplateCatalog",
        "webPartCatalog",
        "masterPageCatalog",
        "solutionCatalog",
        "themeCatalog",
        "userInfo",
        "maintenanceLogs",
    }
)


def _utc_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _cfg_val(overrides: Optional[Dict[str, str]], *keys: str, env_key: str = "") -> str:
    if overrides:
        for k in keys:
            val = str(overrides.get(k) or "").strip()
            if val:
                return val
    if env_key:
        return (os.getenv(env_key) or "").strip()
    return ""


def _normalize_sharepoint_site_ref(raw_site: str) -> str:
    """Normalize SharePoint site URL/path/ID to a Graph `/sites/{ref}` segment."""
    s = (raw_site or "").strip().rstrip("/")
    if not s:
        return ""
    if s.startswith(("https://", "http://")):
        parsed = urllib.parse.urlparse(s)
        host = parsed.netloc
        path = (parsed.path or "").strip("/")
        if host and path:
            return f"{host}:/{path}:"
        if host:
            return host
    if ":/" in s and not s.endswith(":"):
        parts = s.split(":/", 1)
        return f"{parts[0]}:/{parts[1].strip('/')}:"
    return s


def _ingest_bytes(
    sources_store: Any,
    filename: str,
    raw_bytes: bytes,
    category: str,
    *,
    table_name: str = "",
    selected_columns: Optional[List[str]] = None,
    column_types: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        return sources_store.ingest_csv(
            filename,
            raw_bytes,
            table_name=table_name,
            selected_columns=selected_columns,
            column_types=column_types,
        )
    if ext == ".xlsx":
        return sources_store.ingest_xlsx(filename, raw_bytes)
    if ext == ".parquet":
        return sources_store.ingest_parquet(
            filename,
            raw_bytes,
            table_name=table_name,
            selected_columns=selected_columns,
            column_types=column_types,
        )
    return sources_store.ingest_document(filename, raw_bytes, category=category)


def _suggest_table_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", str(raw or "").strip().lower()).strip("_") or "dataset"
    if cleaned[0].isdigit():
        cleaned = f"tbl_{cleaned}"
    return cleaned if cleaned.startswith("src_") else f"src_{cleaned[:44].rstrip('_')}"


def _infer_col_type_simple(values: List[Any]) -> str:
    non_empty = [str(v).strip() for v in values if v is not None and str(v).strip() != ""]
    if not non_empty:
        return "TEXT"
    all_int = True
    all_real = True
    for s in non_empty[:100]:
        try:
            int(s)
        except ValueError:
            all_int = False
        try:
            float(s)
        except ValueError:
            all_real = False
    if all_int:
        return "INTEGER"
    if all_real:
        return "REAL"
    return "TEXT"


def _flatten_sp_value(val: Any) -> Any:
    if isinstance(val, dict):
        if "LookupValue" in val:
            return val["LookupValue"]
        if "Url" in val:
            return val["Url"]
        if "DisplayName" in val:
            return val["DisplayName"]
        return json.dumps(val)
    if isinstance(val, list):
        return ", ".join(str(_flatten_sp_value(x)) for x in val)
    return val


def _filter_sp_fields(fields: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in (fields or {}).items():
        ks = str(k)
        if ks in _SP_INTERNAL_FIELDS or ks.startswith("@odata.") or ks.startswith("_"):
            continue
        out[ks] = _flatten_sp_value(v)
    return out


def _ms_graph_access_token(
    overrides: Optional[Dict[str, str]] = None,
    http_client: Optional[httpx.Client] = None,
) -> str:
    direct = _cfg_val(overrides, "access_token", "ms_graph_access_token", env_key="MS_GRAPH_ACCESS_TOKEN")
    if direct:
        return direct
    tenant = _cfg_val(overrides, "tenant_id", "ms_graph_tenant_id", env_key="MS_GRAPH_TENANT_ID")
    client_id = _cfg_val(overrides, "client_id", "ms_graph_client_id", env_key="MS_GRAPH_CLIENT_ID")
    secret = _cfg_val(overrides, "client_secret", "ms_graph_client_secret", env_key="MS_GRAPH_CLIENT_SECRET")
    if not (tenant and client_id and secret):
        raise ValueError("Missing Microsoft Graph credentials (access token or Tenant ID / Client ID / Client Secret).")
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


def _has_ms_graph_creds(overrides: Optional[Dict[str, str]] = None) -> bool:
    if _cfg_val(overrides, "access_token", "ms_graph_access_token", env_key="MS_GRAPH_ACCESS_TOKEN"):
        return True
    return all(
        (
            _cfg_val(overrides, "tenant_id", "ms_graph_tenant_id", env_key="MS_GRAPH_TENANT_ID"),
            _cfg_val(overrides, "client_id", "ms_graph_client_id", env_key="MS_GRAPH_CLIENT_ID"),
            _cfg_val(overrides, "client_secret", "ms_graph_client_secret", env_key="MS_GRAPH_CLIENT_SECRET"),
        )
    )


def _gdrive_access_token(
    overrides: Optional[Dict[str, str]] = None,
    http_client: Optional[httpx.Client] = None,
) -> str:
    direct = _cfg_val(overrides, "access_token", "gdrive_access_token", env_key="GDRIVE_ACCESS_TOKEN")
    if direct:
        return direct
    cid = _cfg_val(overrides, "client_id", "gdrive_client_id", env_key="GDRIVE_CLIENT_ID")
    csec = _cfg_val(overrides, "client_secret", "gdrive_client_secret", env_key="GDRIVE_CLIENT_SECRET")
    rtok = _cfg_val(overrides, "refresh_token", "gdrive_refresh_token", env_key="GDRIVE_REFRESH_TOKEN")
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
    sa_json = _cfg_val(overrides, "credentials_json", "gdrive_credentials_json", env_key="GDRIVE_CREDENTIALS_JSON")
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
        "Missing Google Drive credentials (access token, OAuth refresh token, or Service Account JSON)."
    )


def _has_gdrive_creds(overrides: Optional[Dict[str, str]] = None) -> bool:
    if _cfg_val(overrides, "access_token", "gdrive_access_token", env_key="GDRIVE_ACCESS_TOKEN"):
        return True
    if all(
        (
            _cfg_val(overrides, "client_id", "gdrive_client_id", env_key="GDRIVE_CLIENT_ID"),
            _cfg_val(overrides, "client_secret", "gdrive_client_secret", env_key="GDRIVE_CLIENT_SECRET"),
            _cfg_val(overrides, "refresh_token", "gdrive_refresh_token", env_key="GDRIVE_REFRESH_TOKEN"),
        )
    ):
        return True
    return bool(_cfg_val(overrides, "credentials_json", "gdrive_credentials_json", env_key="GDRIVE_CREDENTIALS_JSON"))


class SharePointConnector:
    id = "sharepoint"
    label = "SharePoint"

    def is_configured(self, overrides: Optional[Dict[str, str]] = None) -> bool:
        site = _cfg_val(overrides, "site_id", "site_url", "sharepoint_site_id", env_key="SHAREPOINT_SITE_ID")
        return bool(site) and _has_ms_graph_creds(overrides)

    def _endpoints(self, overrides: Optional[Dict[str, str]] = None) -> Tuple[str, str, str]:
        raw_site = _cfg_val(overrides, "site_id", "site_url", "sharepoint_site_id", env_key="SHAREPOINT_SITE_ID")
        site_ref = _normalize_sharepoint_site_ref(raw_site)
        drive_id = _cfg_val(overrides, "drive_id", "sharepoint_drive_id", env_key="SHAREPOINT_DRIVE_ID")
        folder = _cfg_val(overrides, "folder_path", "sharepoint_folder_path", env_key="SHAREPOINT_FOLDER_PATH").strip("/")
        site_base = f"https://graph.microsoft.com/v1.0/sites/{urllib.parse.quote(site_ref, safe=':/')}"
        drive_base = (
            f"https://graph.microsoft.com/v1.0/drives/{urllib.parse.quote(drive_id, safe='')}"
            if drive_id
            else f"{site_base}/drive"
        )
        list_url = (
            f"{drive_base}/root:/{urllib.parse.quote(folder, safe='/')}:/children"
            if folder
            else f"{drive_base}/root/children"
        )
        return site_base, drive_base, list_url

    def browse(
        self,
        *,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        if not self.is_configured(overrides):
            raise ValueError("SharePoint requires Site URL / Site ID and Microsoft Graph credentials.")
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        site_base, _, drive_children_url = self._endpoints(overrides)

        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        out: List[Dict[str, Any]] = []
        try:
            # 1. Discover accessible SharePoint Lists (structured tables)
            try:
                lresp = client.get(
                    f"{site_base}/lists",
                    params={"$select": "id,name,displayName,description,list", "$top": "50"},
                    headers=headers,
                )
                if lresp.status_code == 200:
                    for lst in (lresp.json() or {}).get("value") or []:
                        if not isinstance(lst, dict):
                            continue
                        list_meta = lst.get("list") or {}
                        if list_meta.get("hidden"):
                            continue
                        tpl = str(list_meta.get("template") or "")
                        if tpl in _SP_HIDDEN_TEMPLATES or tpl == "documentLibrary":
                            continue
                        lid = str(lst.get("id") or "").strip()
                        dname = str(lst.get("displayName") or lst.get("name") or "").strip()
                        if not lid or not dname:
                            continue
                        out.append(
                            {
                                "id": lid,
                                "name": str(lst.get("name") or dname),
                                "display_name": dname,
                                "description": str(lst.get("description") or ""),
                                "kind": "sharepoint_list",
                                "format": "list",
                                "size": 0,
                            }
                        )
            except Exception:
                pass

            # 2. Discover Document Library files (CSV, XLSX, Parquet, PDF, DOCX, etc.)
            dresp = client.get(drive_children_url, headers=headers)
            dresp.raise_for_status()
            for item in (dresp.json() or {}).get("value") or []:
                if not isinstance(item, dict) or "file" not in item:
                    continue
                name = str(item.get("name") or "").strip()
                ext = Path(name).suffix.lower()
                if ext not in SUPPORTED_SYNC_EXTS:
                    continue
                kind = "table_file" if ext in TABLE_EXTS else "document"
                out.append(
                    {
                        "id": str(item.get("id") or ""),
                        "name": name,
                        "display_name": name,
                        "description": "",
                        "kind": kind,
                        "format": ext.lstrip("."),
                        "size": int(item.get("size") or 0),
                    }
                )
        finally:
            if own_client:
                client.close()
        return out

    def preview_item(
        self,
        sources_store: Any,
        item_id: str,
        *,
        kind: str,
        name: str = "",
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        if not self.is_configured(overrides):
            raise ValueError("SharePoint requires Site URL / Site ID and Microsoft Graph credentials.")
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        site_base, drive_base, _ = self._endpoints(overrides)
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        try:
            if kind == "sharepoint_list":
                cols_resp = client.get(f"{site_base}/lists/{urllib.parse.quote(item_id, safe='')}/columns", headers=headers)
                declared_cols: Dict[str, str] = {}
                if cols_resp.status_code == 200:
                    for c in (cols_resp.json() or {}).get("value") or []:
                        if not isinstance(c, dict) or c.get("hidden"):
                            continue
                        cname = str(c.get("name") or "").strip()
                        if not cname or cname in _SP_INTERNAL_FIELDS or cname.startswith("_"):
                            continue
                        ctype = "TEXT"
                        if "number" in c or "currency" in c:
                            ctype = "REAL"
                        declared_cols[cname] = ctype

                items_resp = client.get(
                    f"{site_base}/lists/{urllib.parse.quote(item_id, safe='')}/items",
                    params={"expand": "fields", "$top": "20"},
                    headers=headers,
                )
                items_resp.raise_for_status()
                raw_items = (items_resp.json() or {}).get("value") or []
                rows = [_filter_sp_fields(it.get("fields") or {}) for it in raw_items if isinstance(it, dict)]

                all_keys: List[str] = []
                for r in rows:
                    for k in r.keys():
                        if k not in all_keys:
                            all_keys.append(k)
                if not all_keys:
                    all_keys = list(declared_cols.keys())

                columns: List[Dict[str, Any]] = []
                for k in all_keys:
                    vals = [r.get(k) for r in rows]
                    samples: List[str] = []
                    for v in vals:
                        sv = str(v).strip() if v is not None else ""
                        if sv and sv not in samples:
                            samples.append(sv[:64])
                        if len(samples) >= 3:
                            break
                    inferred = _infer_col_type_simple(vals) if rows else declared_cols.get(k, "TEXT")
                    columns.append(
                        {
                            "column_name": k,
                            "inferred_type": inferred,
                            "sample_values": samples,
                        }
                    )
                display = name or item_id
                return {
                    "item_id": item_id,
                    "name": display,
                    "kind": "sharepoint_list",
                    "suggested_table_name": _suggest_table_name(display),
                    "row_count_estimate": len(rows),
                    "columns": columns,
                }

            if kind == "table_file":
                meta_resp = client.get(f"{drive_base}/items/{urllib.parse.quote(item_id, safe='')}", headers=headers)
                meta_resp.raise_for_status()
                meta = meta_resp.json() or {}
                fname = str(meta.get("name") or name or "file.csv")
                dl_url = meta.get("@microsoft.graph.downloadUrl") or f"{drive_base}/items/{urllib.parse.quote(item_id, safe='')}/content"
                dl_headers = {} if "@microsoft.graph.downloadUrl" in meta else headers
                fresp = client.get(dl_url, headers=dl_headers)
                fresp.raise_for_status()
                info = sources_store.inspect_tabular_bytes(fname, fresp.content)
                return {"item_id": item_id, "name": fname, "kind": "table_file", **info}

            return {
                "item_id": item_id,
                "name": name or item_id,
                "kind": "document",
                "note": "Document will be extracted (with OCR fallback for scanned PDFs/images) and indexed for cited search.",
                "columns": [],
            }
        finally:
            if own_client:
                client.close()

    def import_items(
        self,
        sources_store: Any,
        items: List[Dict[str, Any]],
        *,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        if not self.is_configured(overrides):
            raise ValueError("SharePoint requires Site URL / Site ID and Microsoft Graph credentials.")
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        site_base, drive_base, _ = self._endpoints(overrides)
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        imported: List[Dict[str, Any]] = []
        try:
            for spec in items:
                item_id = str(spec.get("id") or "").strip()
                kind = str(spec.get("kind") or "document").strip()
                name = str(spec.get("name") or item_id).strip()
                tbl_override = str(spec.get("table_name") or "").strip()
                sel_cols = spec.get("selected_columns")
                col_types = spec.get("column_types")
                if not item_id:
                    continue
                if kind == "sharepoint_list":
                    items_resp = client.get(
                        f"{site_base}/lists/{urllib.parse.quote(item_id, safe='')}/items",
                        params={"expand": "fields", "$top": str(MAX_LIST_ITEMS)},
                        headers=headers,
                    )
                    items_resp.raise_for_status()
                    raw_items = (items_resp.json() or {}).get("value") or []
                    rows = [_filter_sp_fields(it.get("fields") or {}) for it in raw_items if isinstance(it, dict)]
                    res = sources_store.ingest_records(
                        name,
                        rows,
                        selected_columns=sel_cols if isinstance(sel_cols, list) else None,
                        column_types=col_types if isinstance(col_types, dict) else None,
                        table_name=tbl_override,
                    )
                    imported.append(res)
                else:
                    meta_resp = client.get(f"{drive_base}/items/{urllib.parse.quote(item_id, safe='')}", headers=headers)
                    meta_resp.raise_for_status()
                    meta = meta_resp.json() or {}
                    fname = str(meta.get("name") or name)
                    dl_url = meta.get("@microsoft.graph.downloadUrl") or f"{drive_base}/items/{urllib.parse.quote(item_id, safe='')}/content"
                    dl_headers = {} if "@microsoft.graph.downloadUrl" in meta else headers
                    fresp = client.get(dl_url, headers=dl_headers)
                    fresp.raise_for_status()
                    res = _ingest_bytes(
                        sources_store,
                        fname,
                        fresp.content,
                        category=str(spec.get("category") or "sharepoint"),
                        table_name=tbl_override,
                        selected_columns=sel_cols if isinstance(sel_cols, list) else None,
                        column_types=col_types if isinstance(col_types, dict) else None,
                    )
                    imported.append(res)
        finally:
            if own_client:
                client.close()
        return imported

    def sync(
        self,
        sources_store: Any,
        *,
        force: bool = False,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        if not self.is_configured(overrides):
            raise ValueError("SharePoint requires SHAREPOINT_SITE_ID and MS Graph credentials.")
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        _, base, list_url = self._endpoints(overrides)
        existing_docs = {str(d.get("filename") or "").lower() for d in sources_store.list_documents()}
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
                if not force and ext not in TABLE_EXTS and name.lower() in existing_docs:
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

    def is_configured(self, overrides: Optional[Dict[str, str]] = None) -> bool:
        has_scope = any(
            (
                _cfg_val(overrides, "user_id", "onedrive_user_id", env_key="ONEDRIVE_USER_ID"),
                _cfg_val(overrides, "folder_path", "onedrive_folder_path", env_key="ONEDRIVE_FOLDER_PATH"),
                _cfg_val(overrides, "enabled", "onedrive_enabled", env_key="ONEDRIVE_ENABLED"),
            )
        )
        return (has_scope or bool(overrides and _has_ms_graph_creds(overrides))) and _has_ms_graph_creds(overrides)

    def _endpoints(self, overrides: Optional[Dict[str, str]] = None) -> Tuple[str, str]:
        user_id = _cfg_val(overrides, "user_id", "onedrive_user_id", env_key="ONEDRIVE_USER_ID")
        folder = _cfg_val(overrides, "folder_path", "onedrive_folder_path", env_key="ONEDRIVE_FOLDER_PATH").strip("/")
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
        return base, list_url

    def browse(
        self,
        *,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        if not self.is_configured(overrides):
            raise ValueError("OneDrive requires Microsoft Graph credentials.")
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        _, list_url = self._endpoints(overrides)
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        out: List[Dict[str, Any]] = []
        try:
            resp = client.get(list_url, headers=headers)
            resp.raise_for_status()
            for item in (resp.json() or {}).get("value") or []:
                if not isinstance(item, dict) or "file" not in item:
                    continue
                name = str(item.get("name") or "").strip()
                ext = Path(name).suffix.lower()
                if ext not in SUPPORTED_SYNC_EXTS:
                    continue
                out.append(
                    {
                        "id": str(item.get("id") or ""),
                        "name": name,
                        "display_name": name,
                        "description": "",
                        "kind": "table_file" if ext in TABLE_EXTS else "document",
                        "format": ext.lstrip("."),
                        "size": int(item.get("size") or 0),
                    }
                )
        finally:
            if own_client:
                client.close()
        return out

    def preview_item(
        self,
        sources_store: Any,
        item_id: str,
        *,
        kind: str,
        name: str = "",
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        if kind != "table_file":
            return {
                "item_id": item_id,
                "name": name or item_id,
                "kind": "document",
                "note": "Document will be extracted (with OCR fallback for scanned PDFs/images) and indexed for cited search.",
                "columns": [],
            }
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        base, _ = self._endpoints(overrides)
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        try:
            meta_resp = client.get(f"{base}/items/{urllib.parse.quote(item_id, safe='')}", headers=headers)
            meta_resp.raise_for_status()
            meta = meta_resp.json() or {}
            fname = str(meta.get("name") or name or "file.csv")
            dl_url = meta.get("@microsoft.graph.downloadUrl") or f"{base}/items/{urllib.parse.quote(item_id, safe='')}/content"
            dl_headers = {} if "@microsoft.graph.downloadUrl" in meta else headers
            fresp = client.get(dl_url, headers=dl_headers)
            fresp.raise_for_status()
            info = sources_store.inspect_tabular_bytes(fname, fresp.content)
            return {"item_id": item_id, "name": fname, "kind": "table_file", **info}
        finally:
            if own_client:
                client.close()

    def import_items(
        self,
        sources_store: Any,
        items: List[Dict[str, Any]],
        *,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        base, _ = self._endpoints(overrides)
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        imported: List[Dict[str, Any]] = []
        try:
            for spec in items:
                item_id = str(spec.get("id") or "").strip()
                if not item_id:
                    continue
                meta_resp = client.get(f"{base}/items/{urllib.parse.quote(item_id, safe='')}", headers=headers)
                meta_resp.raise_for_status()
                meta = meta_resp.json() or {}
                fname = str(meta.get("name") or spec.get("name") or item_id)
                dl_url = meta.get("@microsoft.graph.downloadUrl") or f"{base}/items/{urllib.parse.quote(item_id, safe='')}/content"
                dl_headers = {} if "@microsoft.graph.downloadUrl" in meta else headers
                fresp = client.get(dl_url, headers=dl_headers)
                fresp.raise_for_status()
                res = _ingest_bytes(
                    sources_store,
                    fname,
                    fresp.content,
                    category=str(spec.get("category") or "onedrive"),
                    table_name=str(spec.get("table_name") or "").strip(),
                    selected_columns=spec.get("selected_columns") if isinstance(spec.get("selected_columns"), list) else None,
                    column_types=spec.get("column_types") if isinstance(spec.get("column_types"), dict) else None,
                )
                imported.append(res)
        finally:
            if own_client:
                client.close()
        return imported

    def sync(
        self,
        sources_store: Any,
        *,
        force: bool = False,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        if not self.is_configured(overrides):
            raise ValueError("OneDrive requires ONEDRIVE_USER_ID (or ONEDRIVE_ENABLED=1) and MS Graph credentials.")
        token = _ms_graph_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        base, list_url = self._endpoints(overrides)
        existing_docs = {str(d.get("filename") or "").lower() for d in sources_store.list_documents()}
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
                if not force and ext not in TABLE_EXTS and name.lower() in existing_docs:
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

    def is_configured(self, overrides: Optional[Dict[str, str]] = None) -> bool:
        folder_id = _cfg_val(overrides, "folder_id", "gdrive_folder_id", env_key="GDRIVE_FOLDER_ID")
        return bool(folder_id) and _has_gdrive_creds(overrides)

    def browse(
        self,
        *,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        if not self.is_configured(overrides):
            raise ValueError("Google Drive requires Folder ID and Google credentials.")
        folder_id = _cfg_val(overrides, "folder_id", "gdrive_folder_id", env_key="GDRIVE_FOLDER_ID")
        token = _gdrive_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        safe_folder = folder_id.replace("'", "")
        params = {
            "q": f"'{safe_folder}' in parents and trashed = false",
            "pageSize": str(MAX_FILES_PER_SYNC),
            "fields": "files(id,name,mimeType,size)",
        }
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        out: List[Dict[str, Any]] = []
        try:
            resp = client.get("https://www.googleapis.com/drive/v3/files", params=params, headers=headers)
            resp.raise_for_status()
            for f in (resp.json() or {}).get("files") or []:
                if not isinstance(f, dict):
                    continue
                fid = str(f.get("id") or "")
                raw_name = str(f.get("name") or "").strip()
                mime = str(f.get("mimeType") or "")
                if not fid or not raw_name:
                    continue
                if mime in GDRIVE_EXPORT_MIMES:
                    _, export_ext = GDRIVE_EXPORT_MIMES[mime]
                    name = raw_name if raw_name.lower().endswith(export_ext) else f"{raw_name}{export_ext}"
                    kind = "table_file" if export_ext in TABLE_EXTS else "document"
                    fmt = export_ext.lstrip(".")
                else:
                    ext = Path(raw_name).suffix.lower()
                    if ext not in SUPPORTED_SYNC_EXTS:
                        continue
                    name = raw_name
                    kind = "table_file" if ext in TABLE_EXTS else "document"
                    fmt = ext.lstrip(".")
                out.append(
                    {
                        "id": fid,
                        "name": name,
                        "display_name": raw_name,
                        "description": "",
                        "kind": kind,
                        "format": fmt,
                        "mime_type": mime,
                        "size": int(f.get("size") or 0),
                    }
                )
        finally:
            if own_client:
                client.close()
        return out

    def _download_gdrive_file(self, client: httpx.Client, headers: Dict[str, str], fid: str, name: str) -> Tuple[str, bytes]:
        meta_resp = client.get(
            f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(fid, safe='')}",
            params={"fields": "id,name,mimeType"},
            headers=headers,
        )
        meta_resp.raise_for_status()
        meta = meta_resp.json() or {}
        mime = str(meta.get("mimeType") or "")
        raw_name = str(meta.get("name") or name or fid)
        if mime in GDRIVE_EXPORT_MIMES:
            export_mime, export_ext = GDRIVE_EXPORT_MIMES[mime]
            fname = raw_name if raw_name.lower().endswith(export_ext) else f"{raw_name}{export_ext}"
            fresp = client.get(
                f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(fid, safe='')}/export",
                params={"mimeType": export_mime},
                headers=headers,
            )
            fresp.raise_for_status()
            return fname, fresp.content
        fresp = client.get(
            f"https://www.googleapis.com/drive/v3/files/{urllib.parse.quote(fid, safe='')}",
            params={"alt": "media"},
            headers=headers,
        )
        fresp.raise_for_status()
        return raw_name, fresp.content

    def preview_item(
        self,
        sources_store: Any,
        item_id: str,
        *,
        kind: str,
        name: str = "",
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        if kind != "table_file":
            return {
                "item_id": item_id,
                "name": name or item_id,
                "kind": "document",
                "note": "Document will be extracted (with OCR fallback for scanned PDFs/images) and indexed for cited search.",
                "columns": [],
            }
        token = _gdrive_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        try:
            fname, content = self._download_gdrive_file(client, headers, item_id, name)
            info = sources_store.inspect_tabular_bytes(fname, content)
            return {"item_id": item_id, "name": fname, "kind": "table_file", **info}
        finally:
            if own_client:
                client.close()

    def import_items(
        self,
        sources_store: Any,
        items: List[Dict[str, Any]],
        *,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        token = _gdrive_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        own_client = http_client is None
        client = http_client or httpx.Client(timeout=30.0, follow_redirects=True)
        imported: List[Dict[str, Any]] = []
        try:
            for spec in items:
                item_id = str(spec.get("id") or "").strip()
                if not item_id:
                    continue
                fname, content = self._download_gdrive_file(client, headers, item_id, str(spec.get("name") or ""))
                res = _ingest_bytes(
                    sources_store,
                    fname,
                    content,
                    category=str(spec.get("category") or "google_drive"),
                    table_name=str(spec.get("table_name") or "").strip(),
                    selected_columns=spec.get("selected_columns") if isinstance(spec.get("selected_columns"), list) else None,
                    column_types=spec.get("column_types") if isinstance(spec.get("column_types"), dict) else None,
                )
                imported.append(res)
        finally:
            if own_client:
                client.close()
        return imported

    def sync(
        self,
        sources_store: Any,
        *,
        force: bool = False,
        overrides: Optional[Dict[str, str]] = None,
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        if not self.is_configured(overrides):
            raise ValueError("Google Drive requires GDRIVE_FOLDER_ID and Google OAuth or service-account credentials.")
        folder_id = _cfg_val(overrides, "folder_id", "gdrive_folder_id", env_key="GDRIVE_FOLDER_ID")
        token = _gdrive_access_token(overrides=overrides, http_client=http_client)
        headers = {"Authorization": f"Bearer {token}"}
        safe_folder = folder_id.replace("'", "")
        params = {
            "q": f"'{safe_folder}' in parents and trashed = false",
            "pageSize": str(MAX_FILES_PER_SYNC),
            "fields": "files(id,name,mimeType,size)",
        }
        existing_docs = {str(d.get("filename") or "").lower() for d in sources_store.list_documents()}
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
                    if not force and export_ext not in (".xlsx",) and name.lower() in existing_docs:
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
                    if not force and ext not in TABLE_EXTS and raw_name.lower() in existing_docs:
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
    """Thread-safe registry, runtime credential store & explorer for SharePoint, OneDrive, and Google Drive."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connectors = {
            "sharepoint": SharePointConnector(),
            "onedrive": OneDriveConnector(),
            "google_drive": GoogleDriveConnector(),
        }
        self._configs: Dict[str, Dict[str, str]] = {cid: {} for cid in self._connectors}
        self._state: Dict[str, Dict[str, Any]] = {
            cid: {"last_synced_at": "", "files_synced": 0, "last_error": ""}
            for cid in self._connectors
        }

    def configure(self, provider: str, config: Dict[str, Any]) -> None:
        """Store non-empty runtime credential/scope overrides for one provider (never returned in status)."""
        cid = (provider or "").strip().lower()
        if cid not in self._connectors:
            raise ValueError(f"Unknown cloud drive provider '{cid}'.")
        with self._lock:
            merged = dict(self._configs.get(cid) or {})
            for k, v in (config or {}).items():
                if v is None:
                    continue
                sv = str(v).strip()
                if sv:
                    merged[str(k).strip().lower()] = sv
            self._configs[cid] = merged

    def _get_overrides(self, cid: str) -> Dict[str, str]:
        with self._lock:
            return dict(self._configs.get(cid) or {})

    def status(self) -> List[Dict[str, Any]]:
        with self._lock:
            out: List[Dict[str, Any]] = []
            for cid, conn in self._connectors.items():
                st = self._state[cid]
                ov = self._configs.get(cid) or {}
                out.append(
                    {
                        "id": cid,
                        "label": conn.label,
                        "configured": conn.is_configured(ov),
                        "last_synced_at": st["last_synced_at"],
                        "files_synced": st["files_synced"],
                        "last_error": st["last_error"],
                    }
                )
            return out

    def browse(
        self,
        provider: str,
        *,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        cid = (provider or "").strip().lower()
        if cid not in self._connectors:
            raise ValueError(f"Unknown cloud drive provider '{cid}'.")
        return self._connectors[cid].browse(overrides=self._get_overrides(cid), http_client=http_client)

    def preview_item(
        self,
        sources_store: Any,
        provider: str,
        item_id: str,
        *,
        kind: str,
        name: str = "",
        http_client: Optional[httpx.Client] = None,
    ) -> Dict[str, Any]:
        cid = (provider or "").strip().lower()
        if cid not in self._connectors:
            raise ValueError(f"Unknown cloud drive provider '{cid}'.")
        return self._connectors[cid].preview_item(
            sources_store,
            item_id,
            kind=kind,
            name=name,
            overrides=self._get_overrides(cid),
            http_client=http_client,
        )

    def import_items(
        self,
        sources_store: Any,
        provider: str,
        items: List[Dict[str, Any]],
        *,
        http_client: Optional[httpx.Client] = None,
    ) -> List[Dict[str, Any]]:
        cid = (provider or "").strip().lower()
        if cid not in self._connectors:
            raise ValueError(f"Unknown cloud drive provider '{cid}'.")
        imported = self._connectors[cid].import_items(
            sources_store,
            items,
            overrides=self._get_overrides(cid),
            http_client=http_client,
        )
        with self._lock:
            self._state[cid] = {
                "last_synced_at": _utc_iso(),
                "files_synced": len(imported),
                "last_error": "",
            }
        return imported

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
            else [(cid, c) for cid, c in self._connectors.items() if c.is_configured(self._get_overrides(cid))]
        )
        if target_id and target_id not in self._connectors:
            raise ValueError(f"Unknown cloud drive provider '{target_id}'. Expected: sharepoint, onedrive, google_drive.")

        results: List[Dict[str, Any]] = []
        for cid, conn in targets:
            try:
                res = conn.sync(sources_store, force=force, overrides=self._get_overrides(cid), http_client=http_client)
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
