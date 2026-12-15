"""Encrypted file archive.

- Every file is stored once per firm, keyed by the SHA-256 of its content (de-duplication stays
  inside this firm's deployment, so it can never reveal what another firm holds).
- Files are encrypted at rest with a Fernet key kept outside the database.
- A file is removed from disk only when no document refers to it any more.
"""
from __future__ import annotations

import hashlib
import logging
import os
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet

from ..core.config import get_settings

log = logging.getLogger(__name__)


class Archive:
    def __init__(self, root: Path, key: bytes):
        self.root = root
        self.fernet = Fernet(key)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, sha: str) -> Path:
        return self.root / sha[:2] / sha[2:4] / sha

    def put(self, conn, data: bytes) -> str:
        """Store bytes (if new) and record the blob row. Returns the content hash."""
        sha = hashlib.sha256(data).hexdigest()
        row = conn.execute("SELECT sha256 FROM blobs WHERE sha256 = %s", (sha,)).fetchone()
        if row is None:
            path = self._path(sha)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(self.fernet.encrypt(data))
            os.replace(tmp, path)
            conn.execute("INSERT INTO blobs (sha256, size_bytes, stored_path) VALUES (%s, %s, %s) "
                         "ON CONFLICT (sha256) DO NOTHING", (sha, len(data), str(path.relative_to(self.root))))
        return sha

    def get(self, sha: str) -> bytes:
        return self.fernet.decrypt(self._path(sha).read_bytes())

    def release_if_unused(self, conn, sha: str) -> bool:
        """Delete the blob if no document references it. Returns True if deleted."""
        in_use = conn.execute("SELECT 1 FROM documents WHERE blob_sha256 = %s LIMIT 1", (sha,)).fetchone()
        if in_use:
            return False
        conn.execute("DELETE FROM blobs WHERE sha256 = %s", (sha,))
        try:
            self._path(sha).unlink()
        except FileNotFoundError:
            log.warning("Archive file for %s was already missing", sha)
        return True


def _load_or_create_key(data_dir: Path, configured: str | None) -> bytes:
    if configured:
        return configured.encode()
    key_file = data_dir / "archive.key"
    if key_file.exists():
        return key_file.read_bytes().strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    key_file.write_bytes(key)
    os.chmod(key_file, 0o600)
    log.warning("Generated a new archive key at %s. Back it up: without it the archive cannot be read.", key_file)
    return key


@lru_cache
def get_archive() -> Archive:
    s = get_settings()
    return Archive(s.data_dir / "archive", _load_or_create_key(s.data_dir, s.archive_key))
