"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { btnPrimary, cn, fieldClass } from "@/lib/cn";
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

  async function save() {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      await api(`/api/v1/instances/${iid}/sharing`, {
        method: "PUT",
        body: JSON.stringify({
          visibility,
          emails: visibility === "users" ? emails.split(/[\s,，;；]+/).filter(Boolean) : [],
        }),
      });
      setSaved(true);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="border border-line bg-white p-6">
      <h2 className="font-medium">共享</h2>
      <p className="mt-1 text-sm text-muted">
        被共享的人能看到 SSH / Jupyter 连接信息和 root 密码并登录进去；开关机、改配置、释放只有你能做，费用记在你账上。
      </p>
      <div className="mt-3 space-y-2 text-sm">
        {OPTIONS.map((o) => (
          <label key={o.value} className="flex items-center gap-2">
            <input type="radio" name="visibility" checked={visibility === o.value} onChange={() => setVisibility(o.value)} />
            <span>{o.label}</span>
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
        {saved ? <span className="text-sm text-muted">已保存</span> : null}
        {error ? <span className="text-sm text-danger">{error}</span> : null}
      </div>
    </section>
  );
}
