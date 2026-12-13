"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { btnGhost, btnPrimary, cn, fieldClass } from "@/lib/cn";
import type { Sharing, Visibility } from "@/lib/types";

const OPTIONS: { value: Visibility; label: string; hint: string }[] = [
  { value: "private", label: "私有", hint: "只有你自己能看到和登录" },
  { value: "users", label: "指定成员", hint: "填邮箱，这些人能看到连接信息并登录" },
  { value: "members", label: "全部成员", hint: "本站所有登录用户都能看到连接信息并登录" },
];

/** Owner sets who else may see this instance's login details. */
export function SharingForm({ iid, sharing, onSaved }: { iid: string; sharing: Sharing; onSaved: () => void }) {
  const [visibility, setVisibility] = useState<Visibility>(sharing.visibility);
  const [emails, setEmails] = useState(sharing.users.map((u) => u.email).join("\n"));
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  // somebody lost access with the last save: they may still have the password
  const [narrowed, setNarrowed] = useState(false);
  const [rotated, setRotated] = useState<string | null>(null);

  async function rotate() {
    if (!confirm("换一个新密码？SSH 密码和 Jupyter 令牌都会变，Jupyter 会重启，正在跑的 notebook 内核会断开；已经连着的 SSH 会话不受影响。")) return;
    setBusy(true);
    setError(null);
    setRotated(null);
    try {
      const r = await api<{ jupyter_restarted: boolean; running: boolean; other_ssh_keys: number }>(
        `/api/v1/instances/${iid}/password`,
        { method: "POST" },
      );
      const parts = ["已换新密码，上面的连接信息已更新。"];
      if (r.running && !r.jupyter_restarted) parts.push("Jupyter 令牌要等实例下次开机才换。");
      if (!r.running) parts.push("实例下次开机时生效。");
      if (r.other_ssh_keys > 0)
        parts.push(`实例里有 ${r.other_ssh_keys} 个不是你开实例时填的 SSH 公钥（/root/.ssh/authorized_keys），不认识的请删掉。`);
      setRotated(parts.join(""));
      setNarrowed(false);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    setBusy(true);
    setError(null);
    setSaved(false);
    const before = new Set(sharing.users.map((u) => u.email.toLowerCase()));
    const after = new Set(visibility === "users" ? emails.split(/[\s,，;；]+/).filter(Boolean).map((e) => e.toLowerCase()) : []);
    const lost =
      (sharing.visibility === "members" && visibility !== "members") ||
      (sharing.visibility === "users" && visibility !== "members" && [...before].some((e) => !after.has(e)));
    try {
      await api(`/api/v1/instances/${iid}/sharing`, {
        method: "PUT",
        body: JSON.stringify({
          visibility,
          emails: visibility === "users" ? emails.split(/[\s,，;；]+/).filter(Boolean) : [],
        }),
      });
      setSaved(true);
      if (lost) setNarrowed(true);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="border border-line bg-surface p-6">
      <h2 className="font-medium">共享</h2>
      <p className="mt-1 text-sm text-muted">
        被共享的人能看到 SSH / Jupyter 连接信息和 root 密码并登录进去；开关机、改配置、释放只有你能做。
      </p>
      <div className="mt-3 space-y-2 text-sm">
        {OPTIONS.map((o) => (
          <label key={o.value} className="flex items-start gap-2">
            <input type="radio" className="mt-1 shrink-0" name="visibility" checked={visibility === o.value} onChange={() => setVisibility(o.value)} />
            <span className="shrink-0">{o.label}</span>
            <span className="text-muted">{o.hint}</span>
          </label>
        ))}
      </div>
      {visibility === "users" ? (
        <label className="mt-3 block text-sm">
          成员邮箱（每行一个，必须是本站已注册的邮箱）
          <textarea className={fieldClass} rows={3} value={emails} onChange={(e) => setEmails(e.target.value)} />
        </label>
      ) : null}
      {sharing.visibility === "users" && sharing.users.length ? (
        <p className="mt-2 text-xs text-muted">现在共享给：{sharing.users.map((u) => `${u.display_name}（${u.email}）`).join("，")}</p>
      ) : null}
      <div className="mt-4 flex items-center gap-3">
        <button className={cn(btnPrimary)} disabled={busy} onClick={save}>
          保存
        </button>
        <button className={cn(btnGhost)} disabled={busy} onClick={rotate}>
          换密码
        </button>
        {saved ? <span className="text-sm text-muted">已保存</span> : null}
        {error ? <span className="text-sm text-danger">{error}</span> : null}
      </div>
      {narrowed ? (
        <p className="mt-3 border border-line bg-canvas p-3 text-sm">
          收回了共享，但对方如果记下了密码仍然能登录。建议点「换密码」。
        </p>
      ) : null}
      {rotated ? <p className="mt-3 text-sm text-muted">{rotated}</p> : null}
    </section>
  );
}
