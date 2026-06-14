from __future__ import annotations

import base64
import os
from pathlib import Path
from cryptography.fernet import Fernet

BASE_DIR = Path(__file__).resolve().parents[1]
_DEFAULT_DATA = BASE_DIR / "data"
DATA_DIR = Path(os.getenv("DATA_DIR", str(_DEFAULT_DATA))).resolve()
KEY_PATH = DATA_DIR / "master.key"


def get_fernet() -> Fernet:
    DATA_DIR.mkdir(exist_ok=True)
    env_key = os.getenv("APP_SECRET_KEY", "").strip()
    if env_key:
        raw = env_key.encode("utf-8")
        try:
            return Fernet(raw)
        except Exception:
            # If user gave a plain text secret, derive a Fernet-sized key in a simple deterministic way.
            import hashlib
            digest = hashlib.sha256(raw).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    if KEY_PATH.exists():
        key = KEY_PATH.read_bytes()
    else:
        key = Fernet.generate_key()
        KEY_PATH.write_bytes(key)
    return Fernet(key)


def encrypt_bytes(data: bytes) -> bytes:
    return get_fernet().encrypt(data)


def decrypt_bytes(token: bytes) -> bytes:
    return get_fernet().decrypt(token)


def encrypt_text(text: str | None) -> str | None:
    if text is None:
        return None
    return encrypt_bytes(text.encode("utf-8")).decode("utf-8")


def decrypt_text(token: str | None) -> str | None:
    if not token:
        return None
    return decrypt_bytes(token.encode("utf-8")).decode("utf-8")
