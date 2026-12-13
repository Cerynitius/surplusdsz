"use client";

import { AdminPage } from "@/components/admin-tabs";
import { FormEvent, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { api, ApiError } from "@/lib/api";
import { btnPrimary, fieldClass } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import type { Invite } from "@/lib/types";

export default function InvitesPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Invite[]>([]);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function load() {
    api<Invite[]>("/api/v1/invites").then(setRows).catch((err) => setError(err.message));
  }

  useEffect(() => {
    if (user?.is_admin) load();
  }, [user]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const created = await api<Invite>("/api/v1/invites", {
        method: "POST",
        body: JSON.stringify({ code: code.trim() || null }),
      });
      setRows((prev) => [created, ...prev]);
      setCode("");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "生成失败");
    } finally {
      setPending(false);
    }
  }

  const unused = rows.filter((r) => !r.used_by).length;

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">邀请码（{rows.length}，未使用 {unused}）</h1>
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3">
        <label className="text-sm">
          邀请码（留空随机生成）
          <input className={`${fieldClass} w-56`} value={code} onChange={(e) => setCode(e.target.value)} />
        </label>
        <button disabled={pending} className={btnPrimary}>
          {pending ? "生成中" : "生成"}
        </button>
      </form>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {rows.length === 0 ? <p className="text-sm text-muted">还没有邀请码</p> : null}
      <ul className="border border-line bg-surface empty:hidden">
        {rows.map((row) => (
          <li
            key={row.id}
            className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3 text-sm last:border-b-0"
          >
            <span className="font-mono">{row.code}</span>
            <span className="text-muted">
              {row.used_by ? "已使用" : "未使用"} · {formatDateTime(row.created_at)}
            </span>
          </li>
        ))}
      </ul>
    </AdminPage>
  );
}
