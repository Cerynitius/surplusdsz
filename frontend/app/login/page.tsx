"use client";

import { FormEvent, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { api, ApiError } from "@/lib/api";
import { withEncryptedPassword } from "@/lib/login-crypto";
import { btnPrimary, fieldClass } from "@/lib/cn";

export default function LoginPage() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const res = await withEncryptedPassword(password, "login", (enc) =>
        api<{ access_token: string }>("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, enc }),
        }),
      );
      await login(res.access_token);
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "登录失败");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-sm flex-col justify-center px-6">
      <p className="text-sm font-medium tracking-wide">surplusdsz</p>
      <h1 className="mt-3 text-2xl font-semibold">登录</h1>
      <form onSubmit={onSubmit} className="mt-8 space-y-4">
        <label className="block text-sm">
          邮箱
          <input
            type="email"
            required
            autoComplete="username"
            className={fieldClass}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          密码
          <input
            type="password"
            required
            autoComplete="current-password"
            className={fieldClass}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        <button disabled={pending} className={`${btnPrimary} w-full`}>
          {pending ? "登录中" : "登录"}
        </button>
      </form>
      <p className="mt-6 text-sm text-muted">
        没有账号？{" "}
        <Link href="/register" className="text-accent">
          注册
        </Link>
      </p>
    </div>
  );
}
