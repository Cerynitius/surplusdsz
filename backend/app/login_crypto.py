"""Passwords travel encrypted from the browser, also over plain HTTP.

The browser fetches the public key (GET /auth/pubkey), then sends
  {"kid": ..., "k": RSA-OAEP-SHA256(aes_key), "iv": 12 bytes, "d": AES-256-GCM(payload) + tag}
all base64, where payload = {"p": password, "purpose": "login" | "register", "ts": ms, "n": nonce}.
The server accepts a payload once, within MAX_SKEW_S of its timestamp, for the endpoint it
was made for. The key pair lives in memory and is new after every restart; the browser
fetches the key right before each submit, and a stale key id asks it to fetch again.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, status

MAX_SKEW_S = 120
ALG = "RSA-OAEP-256+A256GCM"

_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
_pub_der = _key.public_key().public_bytes(serialization.Encoding.DER,
                                          serialization.PublicFormat.SubjectPublicKeyInfo)
KID = hashlib.sha256(_pub_der).hexdigest()[:16]
_PEM = _key.public_key().public_bytes(serialization.Encoding.PEM,
                                      serialization.PublicFormat.SubjectPublicKeyInfo).decode()
_seen: dict[str, float] = {}
_lock = threading.Lock()


def public_info() -> dict:
    return {"kid": KID, "alg": ALG, "pem": _PEM, "max_skew_s": MAX_SKEW_S}


def _bad(msg: str, code: int = status.HTTP_400_BAD_REQUEST) -> HTTPException:
    return HTTPException(code, msg)


def _b64(v: object) -> bytes:
    try:
        return base64.b64decode(str(v), validate=True)
    except Exception:
        raise _bad("加密数据格式不对")


def open_password(enc: dict, purpose: str) -> str:
    """Decrypt and check one encrypted password; raises HTTPException when it must be refused."""
    if enc.get("kid") != KID:
        # the server restarted since the page fetched the key: the client fetches it again
        raise _bad("登录密钥已更换，请重新提交", status.HTTP_409_CONFLICT)
    try:
        aes_key = _key.decrypt(_b64(enc.get("k")), padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
        plain = AESGCM(aes_key).decrypt(_b64(enc.get("iv")), _b64(enc.get("d")), None)
        payload = json.loads(plain)
    except HTTPException:
        raise
    except Exception:
        raise _bad("密码解密失败")
    if payload.get("purpose") != purpose:
        raise _bad("加密数据用错了地方")
    ts = payload.get("ts")
    now = time.time()
    if not isinstance(ts, (int, float)) or abs(now - ts / 1000) > MAX_SKEW_S:
        raise _bad("请求已过期，请检查本机时间后重试")
    nonce = payload.get("n")
    if not isinstance(nonce, str) or not 16 <= len(nonce) <= 64:
        raise _bad("加密数据格式不对")
    with _lock:
        for n, exp in list(_seen.items()):
            if exp < now:
                del _seen[n]
        if nonce in _seen:
            raise _bad("这个请求已经用过了")
        _seen[nonce] = now + 2 * MAX_SKEW_S
    pw = payload.get("p")
    if not isinstance(pw, str):
        raise _bad("加密数据格式不对")
    return pw
