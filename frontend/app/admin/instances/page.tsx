"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage, actCls, tdCls, thCls } from "@/components/admin-tabs";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { STATUS_LABEL, specLine } from "@/lib/instances";
import type { Instance } from "@/lib/types";

export default function AdminInstancesPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Instance[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Instance[]>("/api/v1/admin/instances").then(setRows).catch((e) => setError(e.message));
  }, []);
  useEffect(() => { if (user?.is_admin) load(); }, [user, load]);

  async function run(id: string, path: string, method: string, body?: object) {
    setBusy(id);
    setError(null);
    try {
      await api(path, { method, body: body ? JSON.stringify(body) : undefined });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "操作失败");
    } finally {
      setBusy(null);
    }
  }

  const running = rows.filter((r) => r.status === "running").length;
  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">全部实例（{rows.length}，运行中 {running}）</h1>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <div className="overflow-x-auto border border-line bg-surface">
        <table className="w-full min-w-[720px] text-sm">
          <thead className="border-b border-line">
            <tr><th className={thCls}>实例</th><th className={thCls}>成员</th><th className={thCls}>机器</th>
              <th className={thCls}>配置</th><th className={thCls}>状态</th><th className={thCls}>创建</th><th className={thCls}>操作</th></tr>
          </thead>
          <tbody>
            {rows.map((i) => (
              <tr key={i.id} className="border-b border-line last:border-b-0">
                <td className={tdCls}><Link href={`/instances/${i.id}`} className="text-accent">{i.name}</Link></td>
                <td className={tdCls}>{i.owner_name}</td>
                <td className={tdCls}>{i.machine_name}</td>
                <td className={tdCls}>{specLine(i.spec)}</td>
                <td className={tdCls}>
                  {STATUS_LABEL[i.status]}
                  {i.note ? <div className="text-xs text-muted">{i.note}</div> : null}
                </td>
                <td className={tdCls}>{formatDateTime(i.created_at)}</td>
                <td className={tdCls}>
                  <div className="flex flex-wrap gap-3">
                    {i.status === "running" ? (
                      <button className={actCls} disabled={busy !== null}
                        onClick={() => confirm(`把「${i.owner_name}」的实例「${i.name}」关机？`) && run(i.id, `/api/v1/instances/${i.id}/stop`, "POST")}>
                        关机
                      </button>
                    ) : (
                      <button className={actCls} disabled={busy !== null}
                        onClick={() => run(i.id, `/api/v1/instances/${i.id}/start`, "POST", { gpu_mode: "normal" })}>
                        开机
                      </button>
                    )}
                    <button className="text-danger hover:underline disabled:opacity-50" disabled={busy !== null}
                      onClick={() => confirm(`释放「${i.owner_name}」的实例「${i.name}」？系统盘和数据盘都会删除，不能恢复。`) && run(i.id, `/api/v1/instances/${i.id}`, "DELETE")}>
                      释放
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
