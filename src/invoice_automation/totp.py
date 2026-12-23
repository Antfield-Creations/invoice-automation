"""TOTP (RFC 6238) code computation from a base32 shared secret.

Used for Proton Mail Bridge and Proton Drive 2FA: the shared secret comes
from PROTON_TOTP_SECRET (environment or gitignored .env), the 6-digit code is
computed at runtime so no static code ever needs to be stored.
"""
import base64
import hashlib
import hmac
import struct
import time


def compute_totp(secret: str, timestamp: int | None = None) -> str:
    """Compute the 6-digit TOTP code for a base32-encoded shared secret.

    Spaces are stripped and the secret is uppercased before decoding, so
    secrets copied from Proton's settings page (which groups digits with
    spaces) work as-is. The code is valid for a 30-second window.
    """
    key = base64.b32decode(secret.replace(' ', '').upper())
    counter = (timestamp if timestamp is not None else int(time.time())) // 30
    digest = hmac.new(key, struct.pack('>Q', counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 10**6
    return str(code).zfill(6)
