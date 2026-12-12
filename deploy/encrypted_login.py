"""Encrypt a password the way the web front end does (see backend app/login_crypto.py).
Needs the `cryptography` package: run scripts with /opt/surplus/api-venv/bin/python."""

import base64
import json
import os
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def encrypt_password(pubkey: dict, password: str, purpose: str = "login") -> dict:
    pub = serialization.load_pem_public_key(pubkey["pem"].encode())
    aes_key, iv = os.urandom(32), os.urandom(12)
    payload = json.dumps({"p": password, "purpose": purpose, "ts": int(time.time() * 1000),
                          "n": os.urandom(16).hex()}).encode()
    k = pub.encrypt(aes_key, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),
                                          algorithm=hashes.SHA256(), label=None))
    b64 = lambda b: base64.b64encode(b).decode()
    return {"kid": pubkey["kid"], "k": b64(k), "iv": b64(iv), "d": b64(AESGCM(aes_key).encrypt(iv, payload, None))}
