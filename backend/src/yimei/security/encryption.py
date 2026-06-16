"""AES-256-GCM encryption utilities for sensitive data at rest.

This module provides authenticated encryption for sensitive values such as
Douyin API tokens, customer phone numbers, and other PII. It uses AES-256-GCM
with a random IV per encryption operation and returns a base64-encoded string
containing ``iv:tag:ciphertext``.

Environment variable:
    ENCRYPTION_KEY: A 32-byte key. Accepts hex (64 chars) or base64 encoding.
"""

from __future__ import annotations

import base64
import os
from typing import Union

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _load_key() -> bytes:
    """Load and normalize the encryption key from the environment."""
    raw = os.environ.get("ENCRYPTION_KEY")
    if not raw:
        raise ValueError("ENCRYPTION_KEY environment variable is not set")

    key_bytes = raw.encode() if isinstance(raw, str) else raw

    # Try hex first (64 hex chars = 32 bytes)
    try:
        decoded = bytes.fromhex(key_bytes.decode())
        if len(decoded) == 32:
            return decoded
    except (ValueError, UnicodeDecodeError):
        pass

    # Fall back to base64
    try:
        decoded = base64.b64decode(key_bytes, validate=True)
        if len(decoded) == 32:
            return decoded
    except ValueError as exc:
        raise ValueError(
            "ENCRYPTION_KEY must be a 32-byte value encoded as hex (64 chars) "
            "or base64"
        ) from exc

    raise ValueError(
        f"ENCRYPTION_KEY must decode to exactly 32 bytes, got {len(decoded)} bytes"
    )


def encrypt(plaintext: Union[str, bytes]) -> str:
    """Encrypt ``plaintext`` using AES-256-GCM.

    Args:
        plaintext: The value to encrypt. Strings are encoded as UTF-8.

    Returns:
        A base64-encoded string of ``iv:tag:ciphertext``.

    Raises:
        TypeError: If ``plaintext`` is not a string or bytes-like object.
        ValueError: If the encryption key is missing or invalid.
    """
    if not isinstance(plaintext, (str, bytes)):
        raise TypeError(f"plaintext must be str or bytes, got {type(plaintext).__name__}")

    data = plaintext.encode("utf-8") if isinstance(plaintext, str) else plaintext
    key = _load_key()
    iv = os.urandom(12)
    aesgcm = AESGCM(key)
    ciphertext_with_tag = aesgcm.encrypt(iv, data, None)

    # AESGCM.encrypt returns ciphertext + tag (tag is the last 16 bytes)
    ciphertext = ciphertext_with_tag[:-16]
    tag = ciphertext_with_tag[-16:]

    combined = iv + tag + ciphertext
    return base64.b64encode(combined).decode("ascii")


def decrypt(ciphertext: Union[str, bytes]) -> str:
    """Decrypt a value produced by :func:`encrypt`.

    Args:
        ciphertext: The base64-encoded ``iv:tag:ciphertext`` string.

    Returns:
        The original plaintext as a UTF-8 string.

    Raises:
        TypeError: If ``ciphertext`` is not a string or bytes-like object.
        ValueError: If the ciphertext is malformed, the key is invalid, or the
            authentication tag does not verify (tampering detected).
    """
    if not isinstance(ciphertext, (str, bytes)):
        raise TypeError(
            f"ciphertext must be str or bytes, got {type(ciphertext).__name__}"
        )

    key = _load_key()

    encoded = ciphertext.encode("ascii") if isinstance(ciphertext, str) else ciphertext
    try:
        combined = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise ValueError("ciphertext is not valid base64") from exc

    if len(combined) < 28:  # 12 bytes IV + 16 bytes tag minimum
        raise ValueError("ciphertext is too short to be valid")

    iv = combined[:12]
    tag = combined[12:28]
    encrypted_data = combined[28:]

    aesgcm = AESGCM(key)
    try:
        plaintext = aesgcm.decrypt(iv, encrypted_data + tag, None)
    except InvalidTag as exc:
        raise ValueError(
            "ciphertext authentication failed: data may be tampered with or "
            "the wrong encryption key is being used"
        ) from exc

    return plaintext.decode("utf-8")
