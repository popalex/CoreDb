"""Value-free identifiers for SQL diagnostics."""

import hashlib


def sql_fingerprint(sql: str) -> str:
    """Return a stable opaque identifier without exposing statement text."""
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()[:16]
