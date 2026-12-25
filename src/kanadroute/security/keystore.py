"""Cross-platform AES-256-GCM keystore for encrypting secrets and API tokens at rest."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_MAGIC = b"AESGCM1"
_AAD = b"kanadroute-keystore-v1"
_NONCE_LEN = 12


class Keystore:
    """AES-256-GCM envelope encryption backed by an env secret or `data/master.key`."""

    def __init__(self, key: bytes) -> None:
        if len(key) != 32:
            raise ValueError("Keystore key must be exactly 32 bytes")
        self._aesgcm = AESGCM(key)

    @classmethod
    def from_settings(cls, data_dir: Path, master_key_env: str | None = None) -> Keystore:
        if master_key_env and master_key_env.strip():
            raw = master_key_env.strip()
            try:
                decoded = base64.b64decode(raw, validate=True)
                if len(decoded) == 32:
                    return cls(decoded)
            except Exception:
                pass
            return cls(hashlib.sha256(raw.encode("utf-8")).digest())

        key_path = data_dir / "master.key"
        data_dir.mkdir(parents=True, exist_ok=True)
        if key_path.exists():
            encoded = key_path.read_text(encoding="utf-8").strip()
            key = base64.b64decode(encoded)
            if len(key) == 32:
                return cls(key)
            raise ValueError(f"Corrupt master key file at {key_path}")

        key = secrets.token_bytes(32)
        tmp = key_path.with_suffix(".tmp")
        tmp.write_text(base64.b64encode(key).decode("ascii"), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, key_path)
        try:
            os.chmod(key_path, 0o600)
        except OSError:
            pass
        return cls(key)

    def encrypt_bytes(self, plaintext: bytes) -> bytes:
        nonce = secrets.token_bytes(_NONCE_LEN)
        ct = self._aesgcm.encrypt(nonce, plaintext, _AAD)
        return _MAGIC + nonce + ct

    def decrypt_bytes(self, blob: bytes) -> bytes:
        if not blob.startswith(_MAGIC) or len(blob) <= len(_MAGIC) + _NONCE_LEN + 16:
            raise ValueError("Invalid keystore ciphertext format")
        nonce_start = len(_MAGIC)
        nonce = blob[nonce_start : nonce_start + _NONCE_LEN]
        ct = blob[nonce_start + _NONCE_LEN :]
        return self._aesgcm.decrypt(nonce, ct, _AAD)

    def encrypt_text(self, text: str) -> bytes:
        return self.encrypt_bytes(text.encode("utf-8"))

    def decrypt_text(self, blob: bytes) -> str:
        return self.decrypt_bytes(blob).decode("utf-8")

    def encrypt_json(self, payload: dict[str, Any]) -> bytes:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return self.encrypt_bytes(encoded)

    def decrypt_json(self, blob: bytes) -> dict[str, Any]:
        data = json.loads(self.decrypt_bytes(blob).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Decrypted secret payload is not a JSON object")
        return data
