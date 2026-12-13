"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage, actCls, tdCls, thCls } from "@/components/admin-tabs";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";

type AdminUser = {
  id: string; email: string; display_name: string; is_admin: boolean; is_handler: boolean; disabled: boolean;
  created_at: string; machines: number; instances: number; running: number;
};

export default function AdminUsersPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<AdminUser[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<AdminUser[]>("/api/v1/admin/users").then(setRows).catch((e) => setMsg({ ok: false, text: e.message }));
  }, []);
  useEffect(() => { if (user?.is_admin) load(); }, [user, load]);

  async function run(id: string, action: () => Promise<string | void>) {
    setBusy(id);
    setMsg(null);
    try {
      const text = await action();
      if (text) setMsg({ ok: true, text });
      load();
    } catch (e) {
      setMsg({ ok: false, text: e instanceof ApiError ? e.message : "操作失败" });
    } finally {
      setBusy(null);
    }
  }
  const patch = (u: AdminUser, body: object) =>
    api(`/api/v1/admin/users/${u.id}`, { method: "PATCH", body: JSON.stringify(body) });

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">成员（{rows.length}）</h1>
      <p className="-mt-3 text-sm text-muted">高级用户可以处理交给高级用户的工单；管理员能处理所有工单。</p>
      {msg ? <p className={msg.ok ? "text-sm text-accent" : "text-sm text-danger"}>{msg.text}</p> : null}
      <div className="overflow-x-auto border border-line bg-surface">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="border-b border-line">
            <tr><th className={thCls}>成员</th><th className={thCls}>身份</th><th className={thCls}>机器</th>
              <th className={thCls}>实例（运行中）</th><th className={thCls}>注册时间</th><th className={thCls}>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((u) => {
              const self = u.id === user?.id;
              return (
                <tr key={u.id} className="border-b border-line last:border-b-0">
                  <td className={tdCls}>
                    <div className="font-medium">{u.display_name}</div>
                    <div className="text-xs text-muted">{u.email}</div>
                  </td>
                  <td className={tdCls}>
                    {u.is_admin ? "管理员" : u.is_handler ? "高级用户" : "成员"}
                    {u.disabled ? <span className="ml-2 text-danger">已停用</span> : null}
                  </td>
                  <td className={tdCls}>{u.machines}</td>
                  <td className={tdCls}>{u.instances}（{u.running}）</td>
                  <td className={tdCls}>{formatDateTime(u.created_at)}</td>
                  <td className={tdCls}>
                    <div className="flex flex-wrap gap-3">
                      <button className={actCls} disabled={busy !== null || self}
                        onClick={() => run(u.id, async () => { await patch(u, { is_admin: !u.is_admin }); })}>
                        {u.is_admin ? "取消管理员" : "设为管理员"}
                      </button>
                      {!u.is_admin ? (
                        <button className={actCls} disabled={busy !== null}
                          onClick={() => run(u.id, async () => { await patch(u, { is_handler: !u.is_handler }); })}>
                          {u.is_handler ? "取消高级用户" : "设为高级用户"}
                        </button>
                      ) : null}
                      <button className={actCls} disabled={busy !== null || self}
                        onClick={() => {
                          if (!u.disabled && !confirm(`停用「${u.display_name}」？对方会立刻被登出、不能再登录，正在运行的实例会被关机。`)) return;
                          run(u.id, async () => { await patch(u, { disabled: !u.disabled }); });
                        }}>
                        {u.disabled ? "启用" : "停用"}
                      </button>
                      <button className={actCls} disabled={busy !== null}
                        onClick={() => {
                          if (!confirm(`给「${u.display_name}」重置密码？对方所有设备上的登录都会失效。`)) return;
                          run(u.id, async () => {
                            const r = await api<{ password: string }>(`/api/v1/admin/users/${u.id}/reset-password`, { method: "POST" });
                            return `${u.display_name}（${u.email}）的新密码：${r.password}　只显示这一次，请转告对方登录后自己改掉。`;
                          });
                        }}>
                        重置密码
                      </button>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </AdminPage>
  );
}
