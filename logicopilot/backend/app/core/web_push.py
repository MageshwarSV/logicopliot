"""Standard Web Push (2026-12-05) - what the `web-push` libraries do, with only `cryptography` + httpx:
encrypt a message for one browser (RFC 8291, aes128gcm), sign a VAPID token (RFC 8292, ES256) and POST
it to that browser's push service (Google, Apple or Mozilla). Used by the sales portal phone app
(app/core/sales_push.py).

Keys: one P-256 pair per server, made once with

    venv/bin/python -m app.core.web_push

which prints the two .env lines (SALES_PUSH_VAPID_PUBLIC / SALES_PUSH_VAPID_PRIVATE). The private key
lives only in the server .env. Changing the keys means every phone turns notifications on again."""
from __future__ import annotations

import base64
import json
import os
import struct
import time
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def _raw_public(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def generate_keys() -> tuple[str, str]:
    """(public, private), both base64url: public = the 65-byte point (starts with B), private = 32 bytes."""
    key = ec.generate_private_key(ec.SECP256R1())
    return b64u(_raw_public(key)), b64u(key.private_numbers().private_value.to_bytes(32, "big"))


def encrypt(payload: bytes, p256dh: str, auth: str, *, _sender: ec.EllipticCurvePrivateKey | None = None,
            _salt: bytes | None = None) -> bytes:
    """RFC 8291: the body for one browser. One record: salt(16) | rs(4) | idlen(1)=65 | sender key(65) | ciphertext."""
    receiver = b64u_dec(p256dh)
    secret = b64u_dec(auth)
    if len(receiver) != 65 or receiver[0] != 4 or len(secret) < 16:
        raise ValueError("not a valid push subscription key")
    receiver_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), receiver)
    sender = _sender or ec.generate_private_key(ec.SECP256R1())
    sender_pub = _raw_public(sender)
    shared = sender.exchange(ec.ECDH(), receiver_key)
    ikm = _hkdf(secret, shared, b"WebPush: info\x00" + receiver + sender_pub, 32)
    salt = _salt or os.urandom(16)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)      # \x02 = last (only) record
    return salt + struct.pack("!I", 4096) + bytes([65]) + sender_pub + body


def vapid_header(endpoint: str, public_b64: str, private_b64: str, subject: str, *, ttl: int = 12 * 3600) -> str:
    """RFC 8292: 'vapid t=<ES256 JWT for the push service>, k=<public key>'."""
    u = urlparse(endpoint)
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + ttl, "sub": subject},
                             separators=(",", ":")).encode())
    key = ec.derive_private_key(int.from_bytes(b64u_dec(private_b64), "big"), ec.SECP256R1())
    r, s = decode_dss_signature(key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={public_b64}"


def send(client: httpx.Client, endpoint: str, p256dh: str, auth: str, message: dict, *, public_b64: str,
         private_b64: str, subject: str) -> int:
    """POST one message; returns the push service's HTTP status (201 = accepted, 404 / 410 = gone)."""
    if not endpoint.startswith("https://"):
        return 400
    body = encrypt(json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode(), p256dh, auth)
    r = client.post(endpoint, content=body, timeout=10, headers={
        "Authorization": vapid_header(endpoint, public_b64, private_b64, subject),
        "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "86400", "Urgency": "high"})
    return r.status_code


if __name__ == "__main__":   # make the server's key pair once
    pub, priv = generate_keys()
    print("# Sales portal push notifications - add to the backend .env, then restart the backend")
    print(f"SALES_PUSH_VAPID_PUBLIC={pub}")
    print(f"SALES_PUSH_VAPID_PRIVATE={priv}")
