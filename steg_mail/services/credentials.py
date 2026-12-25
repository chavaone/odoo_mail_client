"""Authenticated encryption for mailbox credentials; never log secret material."""
import base64
import binascii
import json
import os

from cryptography.fernet import Fernet, InvalidToken

MASTER_KEY_ENV = "STEG_MAIL_MASTER_KEY"
MAX_PASSWORD_LENGTH = 4096


class CredentialError(ValueError):
    """Fixed diagnostic only, never the supplied password, token or key."""


def _cipher():
    key = os.environ.get(MASTER_KEY_ENV)
    if not key:
        raise CredentialError("STEG_MAIL_MASTER_KEY is not configured.")
    try:
        # Fernet uses a URL-safe base64-encoded 32-byte key.
        raw = base64.b64decode(key.encode("ascii"), altchars=b"-_", validate=True)
        if len(raw) != 32 or base64.urlsafe_b64encode(raw).decode("ascii") != key:
            raise ValueError
        return Fernet(key.encode("ascii"))
    except (ValueError, TypeError, UnicodeError, binascii.Error):
        raise CredentialError("STEG_MAIL_MASTER_KEY is invalid.") from None


def encrypt_password(password, binding):
    if (not isinstance(password, str) or not password or len(password) > MAX_PASSWORD_LENGTH
            or "\0" in password or "\r" in password or "\n" in password):
        raise CredentialError("Enter a nonempty supported mailbox password.")
    try:
        payload = json.dumps([binding, password], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (UnicodeError, TypeError, ValueError):
        raise CredentialError("Invalid mailbox credential.") from None
    return _cipher().encrypt(payload).decode("ascii")


def decrypt_password(token, binding):
    cipher = _cipher()
    try:
        payload = json.loads(cipher.decrypt(token.encode("ascii")).decode("utf-8"))
        # Bind the ciphertext to the account, protocol and remote endpoint.
        # This also prevents using the stored password against a changed host.
        if (not isinstance(payload, list) or len(payload) != 2 or payload[0] != binding
                or not isinstance(payload[1], str) or not payload[1]):
            raise ValueError
        return payload[1]
    except (InvalidToken, ValueError, TypeError, AttributeError, UnicodeError):
        raise CredentialError("Cannot decrypt mailbox password. Check the master key and connection settings, or enter a new password.") from None
