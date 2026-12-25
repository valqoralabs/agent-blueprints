"""
Root Valqora entrypoint shim for `python3 -m valqora.serve`.
# [VALQORA:SPLIT_FILE_CONTRACT]
"""

from agent.app import app

__all__ = ["app"]
