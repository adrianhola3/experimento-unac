"""Pure-python EC P-256 key generation for the extension manifest "key".

Chrome derives an extension id as the first 16 bytes of the SHA-256 of the
DER-encoded public key (SPKI), rendered as lowercase hex mapped to [a-p].
A manifest without a "key" gets an id derived from the packer path instead,
which changes per machine and breaks the forced-install policy. Embedding a
fixed key pins the id forever.

No external dependencies: the P-256 curve math and DER encoding are inline.
"""
import hashlib
import os
import unittest

# --- P-256 (prime256v1) domain parameters -------------------------------
# Official values from SEC 2 / noble-curves (paulmillr), verified against G.
P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
A = P - 3
B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
GX = 0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296
GY = 0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5


def _inv(x: int) -> int:
    return pow(x, P - 2, P)


def _add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P == 0:
        return None
    s = ((y2 - y1) * _inv((x2 - x1) % P)) % P if x1 != x2 else ((3 * x1 * x1 + A) * _inv(2 * y1)) % P
    x3 = (s * s - x1 - x2) % P
    y3 = (s * (x1 - x3) - y1) % P
    return (x3, y3)


def _mul(k: int, point):
    result = None
    addend = point
    while k:
        if k & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        k >>= 1
    return result


def _der_len(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    out = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(out)]) + out


def _der_seq(parts: list[bytes]) -> bytes:
    body = b"".join(parts)
    return b"\x30" + _der_len(len(body)) + body


def _der_oid(oid: bytes) -> bytes:
    return b"\x06" + _der_len(len(oid)) + oid


def public_key_der(x: int, y: int) -> bytes:
    """DER SubjectPublicKeyInfo for an uncompressed P-256 public key."""
    point = b"\x04" + x.to_bytes(32, "big") + y.to_bytes(32, "big")
    alg = _der_seq([
        _der_oid(b"\x2a\x86\x48\x6e\x48\x01\x01"),  # id-ecPublicKey
        _der_oid(b"\x2a\x86\x48\x6e\x48\x04\x19"),  # prime256v1
    ])
    bits = b"\x00" + point  # 0x00 = no leading padding bits
    return _der_seq([alg, b"\x03" + _der_len(len(bits)) + bits])


def extension_id(der: bytes) -> str:
    digest = hashlib.sha256(der).digest()
    return "".join("abcdefghijklmnop"[b >> 4] + "abcdefghijklmnop"[b & 0x0F] for b in digest[:16])


def generate(d: int) -> tuple[bytes, str]:
    if not 1 <= d < N:
        raise ValueError("d out of range")
    x, y = _mul(d, (GX, GY))
    der = public_key_der(x, y)
    return der, extension_id(der)


def generate_random() -> tuple[bytes, str]:
    d = int.from_bytes(os.urandom(32), "big") % (N - 1) + 1
    return generate(d)


class ExtKeyTests(unittest.TestCase):
    def test_id_shape(self):
        der, ext_id = generate_random()
        self.assertRegex(ext_id, r"^[a-p]{32}$")

    def test_id_stable_for_same_key(self):
        der, ext_id = generate(12345)
        self.assertEqual(der, public_key_der(*_mul(12345, (GX, GY))))
        self.assertEqual(ext_id, extension_id(der))

    def test_der_header(self):
        der, _ = generate(1)
        self.assertTrue(der.startswith(b"\x30"))  # SEQUENCE
        self.assertIn(b"\x2a\x86\x48\x6e\x48\x01\x01", der)  # ecPublicKey oid
        # Length byte must describe the actual body length (short or long form).
        first = der[1]
        if first & 0x80:
            declared = int.from_bytes(der[2 : 2 + (first & 0x7F)], "big")
            self.assertEqual(len(der), 2 + (first & 0x7F) + declared)
        else:
            self.assertEqual(len(der), 2 + first)

    def test_point_on_curve(self):
        x, y = _mul(7, (GX, GY))
        self.assertEqual((y * y) % P, (x * x * x + A * x + B) % P)


if __name__ == "__main__":
    unittest.main()

class ManifestKeyTests(unittest.TestCase):
    """The committed manifest key must pin the forced-install policy id."""

    EXPECTED_ID = "eiiicmlpijhmlbbcefhnmjfginlajcac"

    def test_manifest_key_matches_policy_id(self):
        import json
        from pathlib import Path
        manifest = json.loads((Path(__file__).resolve().parent.parent / "extension" / "manifest.json").read_text(encoding="utf-8"))
        import base64
        der = base64.b64decode(manifest["key"])
        self.assertEqual(extension_id(der), self.EXPECTED_ID)
        self.assertRegex(self.EXPECTED_ID, r"^[a-p]{32}$")
        self.assertEqual(manifest.get("incognito"), "spanning")
