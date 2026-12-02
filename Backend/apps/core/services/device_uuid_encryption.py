import base64
import secrets
import uuid

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


_FORMAT_VERSION = "v1"
_SALT_SIZE = 16
_KDF_ITERATIONS = 600_000


def _fernet_for_secret_code(secret_code, salt):
    key = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=_KDF_ITERATIONS,
    ).derive(secret_code.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_device_uuid(device_uuid, secret_code):
    if not secret_code:
        raise ValueError("A non-empty secret code is required to encrypt a device UUID.")

    plaintext = str(uuid.UUID(str(device_uuid))).encode("ascii")
    salt = secrets.token_bytes(_SALT_SIZE)
    token = _fernet_for_secret_code(secret_code, salt).encrypt(plaintext)
    encoded_salt = base64.urlsafe_b64encode(salt).decode("ascii").rstrip("=")
    return f"{_FORMAT_VERSION}${encoded_salt}${token.decode('ascii')}"


def decrypt_device_uuid(encrypted_uuid, secret_code):
    if not secret_code:
        raise ValueError("A non-empty secret code is required to decrypt a device UUID.")

    try:
        version, encoded_salt, token = encrypted_uuid.split("$", 2)
        if version != _FORMAT_VERSION:
            raise ValueError("Unsupported encrypted device UUID format.")

        salt = base64.urlsafe_b64decode(
            encoded_salt + "=" * (-len(encoded_salt) % 4)
        )
        plaintext = _fernet_for_secret_code(
            secret_code,
            salt,
        ).decrypt(token.encode("ascii"))
        return str(uuid.UUID(plaintext.decode("ascii")))
    except (InvalidToken, UnicodeDecodeError, ValueError) as error:
        raise ValueError(
            "Invalid encrypted device UUID or secret code."
        ) from error
