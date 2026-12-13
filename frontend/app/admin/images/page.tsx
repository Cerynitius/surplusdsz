"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage, tdCls, tdWrapCls, thCls } from "@/components/admin-tabs";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { UserImage } from "@/lib/types";

type AdminImage = UserImage & { owner_name: string | null };

export default function AdminImagesPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<AdminImage[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<AdminImage[]>("/api/v1/admin/images").then(setRows).catch((e) => setError(e.message));
  }, []);
  useEffect(() => { if (user?.is_admin) load(); }, [user, load]);

  async function remove(img: AdminImage) {
    if (!confirm(`删除「${img.owner_name}」的镜像「${img.name}」？删除后不能恢复；已经用它建好的实例不受影响。`)) return;
    setBusy(img.id);
    setError(null);
    try {
      await api(`/api/v1/images/${img.id}`, { method: "DELETE" });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "删除失败");
    } finally {
      setBusy(null);
    }
  }

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">成员保存的镜像（{rows.length}）</h1>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {rows.length === 0 ? <p className="text-sm text-muted">还没有人保存镜像</p> : (
        <div className="overflow-x-auto border border-line bg-surface">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="border-b border-line">
              <tr><th className={thCls}>镜像</th><th className={thCls}>成员</th><th className={thCls}>机器</th>
                <th className={thCls}>大小</th><th className={thCls}>状态</th><th className={thCls}>保存时间</th><th className={thCls}>操作</th></tr>
            </thead>
            <tbody>
              {rows.map((img) => (
                <tr key={img.id} className="border-b border-line last:border-b-0">
                  <td className={tdCls}>{img.name}<div className="text-xs text-muted">来自 {img.source_name ?? "实例"}</div></td>
                  <td className={tdCls}>{img.owner_name}</td>
                  <td className={tdCls}>{img.machine_name}</td>
                  <td className={tdCls}>{img.size_gb != null ? `${img.size_gb} GB` : "—"}</td>
                  <td className={tdWrapCls}>{img.status === "ready" ? "可用" : img.status === "saving" ? "保存中" : `失败：${img.error ?? ""}`}</td>
                  <td className={tdCls}>{formatDateTime(img.created_at)}</td>
                  <td className={tdCls}>
                    <button className="text-danger hover:underline disabled:opacity-50" disabled={busy !== null} onClick={() => remove(img)}>删除</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </AdminPage>
  );
}
