from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def _get_or_create_key() -> bytes:
    key_file = settings.storage_dir / "secrets.key"
    if key_file.is_file():
        return key_file.read_bytes().strip()
    key = Fernet.generate_key()
    key_file.write_bytes(key)
    try:
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return key


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    f = Fernet(_get_or_create_key())
    return f.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    f = Fernet(_get_or_create_key())
    try:
        return f.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return f"{value[:4]}...{value[-4:]}"


def sanitize_filename(name: str, fallback: str = "file") -> str:
    """Strip path separators and unsafe/filter-breaking characters to prevent path traversal."""
    base = Path(name).name
    cleaned = re.sub(r'[<>:"/\\|?*,\';\[\]\x00-\x1f]', "_", base).strip(". ")
    return cleaned or fallback


def validate_safe_path(path_str: str, must_exist: bool = False) -> Path:
    """Resolve path safely, rejecting null bytes and optionally verifying existence."""
    if "\x00" in path_str:
        raise ValueError("Invalid path containing null byte")
    p = Path(path_str).expanduser().resolve()
    if must_exist and not p.exists():
        raise FileNotFoundError(f"Path does not exist: {p}")
    return p


def ensure_within_directory(target: Path, allowed_root: Path) -> Path:
    resolved_target = target.resolve()
    resolved_root = allowed_root.resolve()
    if resolved_target != resolved_root and resolved_root not in resolved_target.parents:
        raise PermissionError(f"Path traversal blocked: {resolved_target} outside {resolved_root}")
    return resolved_target
