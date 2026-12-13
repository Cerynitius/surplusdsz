"use client";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { ContactBlock } from "@/components/contact-block";
import { MachineTable } from "@/components/machine-card";
import { api, ApiError, setToken } from "@/lib/api";
import { encryptPassword, fetchPubKey } from "@/lib/login-crypto";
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
        <section className="border border-line bg-surface p-5">
          {user.bio ? <p className="mb-4">{user.bio}</p> : null}
          <h2 className="mb-2 text-sm text-muted">联系方式</h2>
          <ContactBlock person={user} empty="暂无" />
        </section>
      )}

      <PasswordForm />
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
    <form onSubmit={submit} className="space-y-4 border border-line bg-surface p-5">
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

function PasswordForm() {
  const [open, setOpen] = useState(false);
  const [oldPw, setOldPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [again, setAgain] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [pending, setPending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (newPw !== again) return setMsg({ ok: false, text: "两次输入的新密码不一样" });
    if (newPw.length < 8) return setMsg({ ok: false, text: "新密码至少 8 位" });
    setPending(true);
    setMsg(null);
    try {
      for (let attempt = 0; ; attempt++) {
        const pub = await fetchPubKey();
        try {
          const res = await api<{ access_token: string }>("/api/v1/auth/me/password", {
            method: "POST",
            body: JSON.stringify({ old_enc: encryptPassword(pub, oldPw, "pw_old"), new_enc: encryptPassword(pub, newPw, "pw_new") }),
          });
          setToken(res.access_token);
          break;
        } catch (e) {
          if (attempt === 0 && (e as Error).message?.includes("登录密钥已更换")) continue;
          throw e;
        }
      }
      setOldPw(""); setNewPw(""); setAgain("");
      setMsg({ ok: true, text: "密码已修改。其他设备上的登录已退出，需要用新密码重新登录。" });
    } catch (err) {
      setMsg({ ok: false, text: err instanceof ApiError ? err.message : "修改失败" });
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="border border-line bg-surface p-5">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-medium">登录密码</h2>
        <button type="button" className={btnGhost} onClick={() => { setOpen(!open); setMsg(null); }}>
          {open ? "取消" : "修改密码"}
        </button>
      </div>
      {open ? (
        <form onSubmit={submit} className="mt-3 grid max-w-sm gap-3 text-sm">
          <label>当前密码<input type="password" autoComplete="current-password" className={fieldClass} value={oldPw} onChange={(e) => setOldPw(e.target.value)} required /></label>
          <label>新密码（8 到 128 位）<input type="password" autoComplete="new-password" className={fieldClass} value={newPw} onChange={(e) => setNewPw(e.target.value)} required /></label>
          <label>再输一次新密码<input type="password" autoComplete="new-password" className={fieldClass} value={again} onChange={(e) => setAgain(e.target.value)} required /></label>
          <div><button type="submit" className={btnPrimary} disabled={pending}>{pending ? "提交中" : "确认修改"}</button></div>
        </form>
      ) : null}
      {msg ? <p className={msg.ok ? "mt-3 text-sm text-accent" : "mt-3 text-sm text-danger"}>{msg.text}</p> : null}
    </section>
  );
}
