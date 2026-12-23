# app/core/encryption.py
"""
Authenticated encryption at rest for workspace integration secrets using Fernet / MultiFernet.
Supports key rotation via comma-separated keys in INTEGRATION_ENCRYPTION_KEY:
  INTEGRATION_ENCRYPTION_KEY=<new_key>,<old_key>
Values are encrypted with the first (newest) key and decrypted against all listed keys.

Fail-safe rule:
  If INTEGRATION_ENCRYPTION_KEY is missing or invalid when encrypting a secret,
  raise EncryptionConfigurationError — never store new secrets in plaintext.
"""
import logging
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import settings

logger = logging.getLogger(__name__)

ENC_PREFIX = "enc:v1:"

SENSITIVE_KEYS = {
    "api_key",
    "auth_token",
    "secret_key",
    "password",
    "token",
    "client_secret",
    "access_key",
    "private_key",
}


class EncryptionConfigurationError(RuntimeError):
    """Raised when INTEGRATION_ENCRYPTION_KEY is missing or invalid."""


class DecryptionError(RuntimeError):
    """Raised when an encrypted credential cannot be decrypted with configured keys."""


def _build_fernet(raw_keys: Optional[str] = None) -> MultiFernet:
    source = raw_keys if raw_keys is not None else settings.INTEGRATION_ENCRYPTION_KEY
    key_list = [k.strip() for k in (source or "").split(",") if k.strip()]
    if not key_list:
        raise EncryptionConfigurationError(
            "INTEGRATION_ENCRYPTION_KEY is not configured. Refusing to store secrets in plaintext."
        )
    fernets = []
    for k in key_list:
        try:
            fernets.append(Fernet(k.encode("utf-8")))
        except Exception as exc:
            raise EncryptionConfigurationError(
                "INTEGRATION_ENCRYPTION_KEY contains an invalid Fernet key."
            ) from exc
    return MultiFernet(fernets)


def is_sensitive_key(key: str) -> bool:
    return key.lower() in SENSITIVE_KEYS


def is_encrypted_value(value: object) -> bool:
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def encrypt_secret(plaintext: str, raw_keys: Optional[str] = None) -> str:
    if not plaintext or is_encrypted_value(plaintext):
        return plaintext
    mf = _build_fernet(raw_keys)
    token = mf.encrypt(plaintext.encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(value: str, raw_keys: Optional[str] = None) -> str:
    if not value or not is_encrypted_value(value):
        # Legacy plaintext transition value — never log value itself
        if value:
            logger.warning("Read legacy unencrypted integration secret; re-save integration to encrypt at rest.")
        return value
    mf = _build_fernet(raw_keys)
    token_str = value[len(ENC_PREFIX):]
    try:
        return mf.decrypt(token_str.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise DecryptionError(
            "Stored integration secret could not be decrypted with the current INTEGRATION_ENCRYPTION_KEY."
        ) from exc


def encrypt_config(cfg: dict, raw_keys: Optional[str] = None) -> dict:
    """Encrypt all sensitive fields in an integration config dict; preserve non-secret fields."""
    out = {}
    for k, v in (cfg or {}).items():
        if is_sensitive_key(k) and isinstance(v, str) and v and not is_encrypted_value(v):
            out[k] = encrypt_secret(v, raw_keys=raw_keys)
        else:
            out[k] = v
    return out


def decrypt_config(cfg: dict, raw_keys: Optional[str] = None) -> dict:
    """Return a copy of integration config with sensitive fields decrypted in memory only."""
    out = {}
    for k, v in (cfg or {}).items():
        if is_sensitive_key(k) and isinstance(v, str) and v:
            out[k] = decrypt_secret(v, raw_keys=raw_keys)
        else:
            out[k] = v
    return out


def mask_config(cfg: dict) -> dict:
    """Mask sensitive fields without decrypting them (safe for API responses)."""
    masked = {}
    for k, v in (cfg or {}).items():
        if is_sensitive_key(k) and isinstance(v, str) and v:
            if is_encrypted_value(v):
                masked[k] = "••••••••"
            else:
                masked[k] = ("•" * 8) + v[-4:] if len(v) > 4 else "••••••••"
        else:
            masked[k] = v
    return masked


def rotate_encrypted_value(value: str, raw_keys: Optional[str] = None) -> str:
    """Re-encrypt an existing encrypted value using the newest (first) key in MultiFernet."""
    if not value or not is_encrypted_value(value):
        return encrypt_secret(value, raw_keys=raw_keys) if value else value
    mf = _build_fernet(raw_keys)
    token_str = value[len(ENC_PREFIX):]
    rotated = mf.rotate(token_str.encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{rotated}"
