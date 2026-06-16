"""Tests for AES-256-GCM encryption utilities."""

import base64
import os

import pytest

from yimei.security.encryption import decrypt, encrypt


@pytest.fixture(autouse=True)
def _fixed_encryption_key():
    """Provide a deterministic 32-byte key for all tests."""
    key = bytes(range(32))  # 0..31, exactly 32 bytes
    previous = os.environ.get("ENCRYPTION_KEY")
    os.environ["ENCRYPTION_KEY"] = base64.b64encode(key).decode("ascii")
    yield
    if previous is None:
        os.environ.pop("ENCRYPTION_KEY", None)
    else:
        os.environ["ENCRYPTION_KEY"] = previous


def test_round_trip_string():
    plaintext = "sensitive customer phone: 138-0000-0000"
    ciphertext = encrypt(plaintext)
    assert isinstance(ciphertext, str)
    assert decrypt(ciphertext) == plaintext


def test_round_trip_bytes():
    plaintext = b"raw bytes payload"
    ciphertext = encrypt(plaintext)
    assert decrypt(ciphertext) == plaintext.decode("utf-8")


def test_different_inputs_produce_different_ciphertexts():
    # Random IV means identical plaintexts should encrypt to different values
    ciphertext_a = encrypt("same text")
    ciphertext_b = encrypt("same text")
    assert ciphertext_a != ciphertext_b


def test_tampering_detected():
    ciphertext = encrypt("original")
    combined = base64.b64decode(ciphertext)
    tampered = base64.b64encode(combined[:-1] + bytes([combined[-1] ^ 0xFF])).decode()

    with pytest.raises(ValueError, match="authentication failed"):
        decrypt(tampered)


def test_wrong_key_detected():
    ciphertext = encrypt("original")
    original_key = os.environ["ENCRYPTION_KEY"]
    os.environ["ENCRYPTION_KEY"] = base64.b64encode(bytes(range(32, 64))).decode("ascii")

    try:
        with pytest.raises(ValueError, match="authentication failed"):
            decrypt(ciphertext)
    finally:
        os.environ["ENCRYPTION_KEY"] = original_key


def test_missing_key_raises():
    del os.environ["ENCRYPTION_KEY"]
    with pytest.raises(ValueError, match="ENCRYPTION_KEY environment variable"):
        encrypt("test")


def test_invalid_key_format_raises():
    os.environ["ENCRYPTION_KEY"] = "not-a-valid-key"
    with pytest.raises(ValueError, match="ENCRYPTION_KEY must be"):
        encrypt("test")


def test_short_key_raises():
    os.environ["ENCRYPTION_KEY"] = base64.b64encode(b"short").decode("ascii")
    with pytest.raises(ValueError, match="exactly 32 bytes"):
        encrypt("test")


def test_non_string_plaintext_raises():
    with pytest.raises(TypeError, match="plaintext must be str or bytes"):
        encrypt(12345)  # type: ignore[arg-type]


def test_non_string_ciphertext_raises():
    with pytest.raises(TypeError, match="ciphertext must be str or bytes"):
        decrypt(12345)  # type: ignore[arg-type]


def test_invalid_base64_ciphertext_raises():
    with pytest.raises(ValueError, match="not valid base64"):
        decrypt("not-base64!!!")


def test_short_ciphertext_raises():
    with pytest.raises(ValueError, match="too short to be valid"):
        decrypt(base64.b64encode(b"short").decode())
