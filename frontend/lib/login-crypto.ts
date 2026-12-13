// Encrypt a password before it leaves the browser (see backend app/login_crypto.py):
// a fresh AES-256-GCM key encrypts {p, purpose, ts, n}; the server's RSA-OAEP-SHA256 key
// wraps the AES key. node-forge is pure JS, so this also works on plain-HTTP pages where
// crypto.subtle is missing; randomness comes from crypto.getRandomValues.

import forge from "node-forge";
import { api } from "@/lib/api";

export type EncryptedPassword = { kid: string; k: string; iv: string; d: string };
type PubKey = { kid: string; alg: string; pem: string; max_skew_s: number };

function randomBytes(n: number): string {
  const a = new Uint8Array(n);
  crypto.getRandomValues(a);
  return String.fromCharCode(...a);
}

function hex(bytes: string): string {
  return Array.from(bytes, (c) => c.charCodeAt(0).toString(16).padStart(2, "0")).join("");
}

export type Purpose = "login" | "register" | "pw_old" | "pw_new";

export async function fetchPubKey(): Promise<PubKey> {
  return api<PubKey>("/api/v1/auth/pubkey", { cache: "no-store" });
}

export function encryptPassword(pub: PubKey, password: string, purpose: Purpose): EncryptedPassword {
  const rsa = forge.pki.publicKeyFromPem(pub.pem);
  const aesKey = randomBytes(32);
  const iv = randomBytes(12);
  const payload = JSON.stringify({ p: password, purpose, ts: Date.now(), n: hex(randomBytes(16)) });

  const cipher = forge.cipher.createCipher("AES-GCM", aesKey);
  cipher.start({ iv, tagLength: 128 });
  cipher.update(forge.util.createBuffer(forge.util.encodeUtf8(payload)));
  cipher.finish();
  const data = cipher.output.getBytes() + cipher.mode.tag.getBytes();

  const wrapped = rsa.encrypt(aesKey, "RSA-OAEP", {
    md: forge.md.sha256.create(),
    mgf1: { md: forge.md.sha256.create() },
  });
  return {
    kid: pub.kid,
    k: forge.util.encode64(wrapped),
    iv: forge.util.encode64(iv),
    d: forge.util.encode64(data),
  };
}

/** Fetch the key, encrypt, send; if the server restarted in between (409), do it once more. */
export async function withEncryptedPassword<T>(
  password: string,
  purpose: Purpose,
  send: (enc: EncryptedPassword) => Promise<T>,
): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    const enc = encryptPassword(await fetchPubKey(), password, purpose);
    try {
      return await send(enc);
    } catch (e) {
      const msg = (e as Error).message ?? "";
      if (attempt === 0 && msg.includes("登录密钥已更换")) continue;
      throw e;
    }
  }
}
