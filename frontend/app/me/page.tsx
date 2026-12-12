"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { ContactBlock } from "@/components/contact-block";
import { MachineTable } from "@/components/machine-card";
import { api, ApiError } from "@/lib/api";
import { btnGhost, btnPrimary, fieldClass } from "@/lib/cn";
import type { Machine, User } from "@/lib/types";

export default function MePage() {
  const { user, refresh } = useAuth();
  const [machines, setMachines] = useState<Machine[]>([]);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    api<Machine[]>("/api/v1/machines?mine=true").then(setMachines).catch(() => setMachines([]));
  }, []);

  if (!user) return null;

  return (
    <div className="space-y-8">
      <header className="flex items-start justify-between gap-4">
        <h1 className="text-xl font-semibold">{user.display_name}</h1>
        <button
          type="button"
          onClick={() => {
            setEditing((value) => !value);
            setError(null);
          }}
          className={btnGhost}
        >
          {editing ? "取消" : "编辑"}
        </button>
      </header>

      {editing ? (
        <ProfileForm
          user={user}
          pending={pending}
          error={error}
          onSubmit={async (payload) => {
            setPending(true);
            setError(null);
            try {
              await api("/api/v1/auth/me", {
                method: "PATCH",
                body: JSON.stringify(payload),
              });
              await refresh();
              setEditing(false);
            } catch (err) {
              setError(err instanceof ApiError ? err.message : "保存失败");
            } finally {
              setPending(false);
            }
          }}
        />
      ) : (
        <section className="border border-line bg-white p-5">
          {user.bio ? <p className="mb-4">{user.bio}</p> : null}
          <h2 className="mb-2 text-sm text-muted">联系方式</h2>
          <ContactBlock person={user} empty="暂无" />
        </section>
      )}

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-medium">机器</h2>
          <Link href="/me/machines" className="text-sm text-accent">
            管理
          </Link>
        </div>
        <MachineTable machines={machines} />
      </section>
    </div>
  );
}

function ProfileForm({
  user,
  pending,
  error,
  onSubmit,
}: {
  user: User;
  pending: boolean;
  error: string | null;
  onSubmit: (payload: Record<string, unknown>) => Promise<void>;
}) {
  const [displayName, setDisplayName] = useState(user.display_name);
  const [bio, setBio] = useState(user.bio ?? "");
  const [contactEmail, setContactEmail] = useState(user.contact_email ?? "");
  const [wechat, setWechat] = useState(user.wechat ?? "");
  const [groupNick, setGroupNick] = useState(user.wechat_group_nick ?? "");
  const [other, setOther] = useState(user.contact_other ?? "");
  const [notify, setNotify] = useState(user.notify_by_email);
  const [keys, setKeys] = useState(user.ssh_pubkeys ?? "");

  function submit(event: FormEvent) {
    event.preventDefault();
    void onSubmit({
      display_name: displayName.trim(),
      bio,
      contact_email: contactEmail,
      wechat,
      wechat_group_nick: groupNick,
      contact_other: other,
      notify_by_email: notify,
      ssh_pubkeys: keys,
    });
  }

  return (
    <form onSubmit={submit} className="space-y-4 border border-line bg-white p-5">
      <label className="block text-sm">
        名称
        <input required className={fieldClass} value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
      </label>
      <label className="block text-sm">
        简介
        <textarea rows={3} maxLength={500} className={fieldClass} value={bio} onChange={(e) => setBio(e.target.value)} />
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="block text-sm">
          联系邮箱
          <input
            type="email"
            className={fieldClass}
            value={contactEmail}
            onChange={(e) => setContactEmail(e.target.value)}
          />
        </label>
        <label className="block text-sm">
          微信
          <input className={fieldClass} value={wechat} onChange={(e) => setWechat(e.target.value)} />
        </label>
        <label className="block text-sm">
          群昵称
          <input className={fieldClass} value={groupNick} onChange={(e) => setGroupNick(e.target.value)} />
        </label>
        <label className="block text-sm">
          其他
          <input className={fieldClass} value={other} onChange={(e) => setOther(e.target.value)} />
        </label>
      </div>
      <label className="block text-sm">
        SSH 公钥（每行一个；之后新建的实例都会带上，可以免密码登录）
        <textarea
          rows={3}
          className={fieldClass + " font-mono text-xs"}
          value={keys}
          placeholder="ssh-ed25519 AAAA... me@laptop"
          onChange={(e) => setKeys(e.target.value)}
        />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} />
        将预约通知发送至登录邮箱
      </label>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <button disabled={pending} className={btnPrimary}>
        {pending ? "保存中" : "保存"}
      </button>
    </form>
  );
}
