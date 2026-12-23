"""TOTP tests using RFC 6238 Appendix B test vectors.

The shared secret is the base32 encoding of the ASCII string
"12345678901234567890" (the RFC 6238 test seed for SHA-1).
"""
import pytest

from invoice_automation.totp import compute_totp

# RFC 6238 test seed: ASCII "12345678901234567890" -> base32
RFC_SECRET = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'

# (timestamp, expected 6-digit code) from RFC 6238 Appendix B (SHA-1, 6 digits)
RFC_VECTORS = [
    (59, '287082'),
    (1111111109, '081804'),
    (1111111111, '050471'),
    (1234567890, '005924'),
    (2000000000, '279037'),
    (20000000000, '353130'),
]


@pytest.mark.parametrize('timestamp,expected', RFC_VECTORS)
def test_compute_totp_rfc_vectors(timestamp, expected):
    assert compute_totp(RFC_SECRET, timestamp=timestamp) == expected


def test_compute_totp_strips_spaces_and_case():
    # Proton displays secrets grouped with spaces; they must work as-is.
    spaced = 'GEZD GNBV GY3T QOJQ GEZD GNBV GY3T QOJQ'
    assert compute_totp(spaced, timestamp=59) == '287082'
    assert compute_totp(spaced.lower(), timestamp=59) == '287082'


def test_compute_totp_default_timestamp_is_current_time(monkeypatch):
    monkeypatch.setattr('time.time', lambda: 59)
    assert compute_totp(RFC_SECRET) == '287082'


def test_compute_totp_produces_zero_padded_code():
    # Find a timestamp whose code has leading zeros and verify padding.
    code = compute_totp(RFC_SECRET, timestamp=1111111109)
    assert code == '081804'
    assert len(code) == 6
