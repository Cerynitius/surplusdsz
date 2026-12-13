"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage, actCls, tdCls, thCls } from "@/components/admin-tabs";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { KIND_LABEL, type Machine } from "@/lib/types";

type AdminMachine = Machine & { owner?: { display_name: string } | null };

export default function AdminMachinesPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<AdminMachine[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<AdminMachine[]>("/api/v1/admin/machines").then(setRows).catch((e) => setError(e.message));
  }, []);
  useEffect(() => { if (user?.is_admin) load(); }, [user, load]);

  async function toggle(m: AdminMachine) {
    setBusy(m.id);
    setError(null);
    try {
      await api(`/api/v1/machines/${m.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !m.is_active }) });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "操作失败");
    } finally {
      setBusy(null);
    }
  }

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">全部机器（{rows.length}）</h1>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <div className="overflow-x-auto border border-line bg-surface">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="border-b border-line">
            <tr><th className={thCls}>机器</th><th className={thCls}>机主</th><th className={thCls}>规格</th>
              <th className={thCls}>按量实例</th><th className={thCls}>状态</th><th className={thCls}>上架时间</th><th className={thCls}>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={m.id} className="border-b border-line last:border-b-0">
                <td className={tdCls}>
                  <Link href={`/machines/${m.id}`} className="text-accent">{m.name}</Link>
                  <div className="text-xs text-muted">{KIND_LABEL[m.kind]}</div>
                </td>
                <td className={tdCls}>{m.owner?.display_name}</td>
                <td className={tdCls}>{m.cpu_cores} 核 · {m.memory_gb} GB{m.gpu_model ? ` · ${m.gpu_model}${m.gpu_count ? ` ×${m.gpu_count}` : ""}` : ""}</td>
                <td className={tdCls}>
                  {m.on_demand ? (m.node_down_since ? <span className="text-danger">节点连不上（{formatDateTime(m.node_down_since)} 起）</span> : "开放") : "—"}
                </td>
                <td className={tdCls}>{m.is_active ? "上架中" : <span className="text-muted">已下架</span>}</td>
                <td className={tdCls}>{formatDateTime(m.created_at)}</td>
                <td className={tdCls}>
                  <div className="flex flex-wrap gap-3">
                    <Link href={`/me/machines/${m.id}`} className={actCls}>编辑</Link>
                    <button className={actCls} disabled={busy !== null}
                      onClick={() => (m.is_active ? confirm(`把「${m.name}」下架？下架后目录里看不到它。`) : true) && toggle(m)}>
                      {m.is_active ? "下架" : "重新上架"}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AdminPage>
  );
}
