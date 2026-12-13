"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage, actCls, tdCls, tdWrapCls, thCls } from "@/components/admin-tabs";
import { api, ApiError } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { STATUS_LABEL as BOOKING_STATUS_LABEL, type Booking } from "@/lib/types";

export default function AdminBookingsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Booking[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Booking[]>("/api/v1/admin/bookings").then(setRows).catch((e) => setError(e.message));
  }, []);
  useEffect(() => { if (user?.is_admin) load(); }, [user, load]);

  async function act(b: Booking, what: "approve" | "reject" | "cancel") {
    setBusy(b.id);
    setError(null);
    try {
      await api(`/api/v1/bookings/${b.id}/${what}`, { method: "POST" });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "操作失败");
    } finally {
      setBusy(null);
    }
  }

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">全部预约（最近 500 条，共 {rows.length}）</h1>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {rows.length === 0 ? <p className="text-sm text-muted">还没有预约</p> : (
        <div className="overflow-x-auto border border-line bg-surface">
          <table className="w-full min-w-[720px] text-sm">
            <thead className="border-b border-line">
              <tr><th className={thCls}>机器</th><th className={thCls}>预约人</th><th className={thCls}>时段</th>
                <th className={thCls}>状态</th><th className={thCls}>备注</th><th className={thCls}>操作</th></tr>
            </thead>
            <tbody>
              {rows.map((b) => (
                <tr key={b.id} className="border-b border-line last:border-b-0">
                  <td className={tdCls}><Link href={`/machines/${b.machine_id}`} className="text-accent">{b.machine_name}</Link></td>
                  <td className={tdCls}>{b.renter_name}</td>
                  <td className={tdCls}>{formatDateTime(b.start_at)} – {formatDateTime(b.end_at)}</td>
                  <td className={tdCls}>{BOOKING_STATUS_LABEL[b.status]}</td>
                  <td className={tdWrapCls}>{b.note}</td>
                  <td className={tdCls}>
                    <div className="flex flex-wrap gap-3">
                      {b.status === "pending" ? (
                        <>
                          <button className={actCls} disabled={busy !== null} onClick={() => act(b, "approve")}>批准</button>
                          <button className={actCls} disabled={busy !== null} onClick={() => act(b, "reject")}>拒绝</button>
                        </>
                      ) : null}
                      {b.status === "pending" || b.status === "approved" ? (
                        <button className={actCls} disabled={busy !== null}
                          onClick={() => confirm(`取消「${b.renter_name}」对「${b.machine_name}」的这条预约？`) && act(b, "cancel")}>
                          取消
                        </button>
                      ) : null}
                    </div>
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
