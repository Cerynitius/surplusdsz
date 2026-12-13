"use client";

import Link from "next/link";
import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import { btnGhost, btnPrimary, cn } from "@/lib/cn";
import { formatRange } from "@/lib/format";
import { KIND_LABEL, STATUS_LABEL, type Booking, type BookingStatus, type MachineKind } from "@/lib/types";

const TONE: Record<BookingStatus, string> = {
  pending: "text-warn-text",
  approved: "text-accent",
  rejected: "text-muted",
  cancelled: "text-muted",
  completed: "text-muted",
};

export function BookingList({
  rows,
  onChange,
  perspective,
  empty = "暂无记录",
}: {
  rows: Booking[];
  onChange: (next: Booking[]) => void;
  perspective: "host" | "renter";
  empty?: string;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function act(id: string, action: "approve" | "reject" | "cancel") {
    setBusy(id);
    setError(null);
    try {
      const updated = await api<Booking>(`/api/v1/bookings/${id}/${action}`, { method: "POST" });
      onChange(rows.map((row) => (row.id === id ? updated : row)));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
    } finally {
      setBusy(null);
    }
  }

  if (rows.length === 0) {
    return <p className="text-sm text-muted">{empty}</p>;
  }

  return (
    <div className="space-y-px border border-line bg-surface">
      {error ? <p className="px-4 py-3 text-sm text-danger">{error}</p> : null}
      {rows.map((row) => {
        const kind = (row.machine_kind as MachineKind | null) ?? null;
        const hostPending = perspective === "host" && row.status === "pending";
        const cancellable = row.status === "pending" || row.status === "approved";
        return (
          <article key={row.id} className="border-b border-line px-4 py-4 last:border-b-0">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <Link href={`/machines/${row.machine_id}`} className="font-medium hover:text-accent">
                  {row.machine_name}
                </Link>
                <p className="mt-1 text-sm text-muted">
                  {kind ? `${KIND_LABEL[kind]} · ` : ""}
                  {formatRange(row.start_at, row.end_at)}
                </p>
                {perspective === "host" || row.note ? (
                <p className="mt-1 text-sm text-muted">
                  {perspective === "host" ? (
                    <>
                      预约人{" "}
                      <Link href={`/people/${row.renter_id}`} className="hover:text-accent">
                        {row.renter_name}
                      </Link>
                    </>
                  ) : null}
                  {row.note ? `${perspective === "host" ? " · " : ""}${row.note}` : ""}
                </p>
                ) : null}
                {row.decision_note ? (
                  <p className="mt-1 text-sm text-muted">
                    {row.status === "rejected" ? "拒绝原因" : "机主说明"}：{row.decision_note}
                  </p>
                ) : null}
                {row.status === "pending" && (row.queue_ahead ?? 0) > 0 ? (
                  <p className="mt-1 text-sm text-warn-ink">
                    排队第 {(row.queue_ahead ?? 0) + 1} 位。先到先得，仅当前序申请未通过时才会考虑。
                  </p>
                ) : null}
              </div>
              <span className={cn("text-xs", TONE[row.status])}>
                {STATUS_LABEL[row.status]}
                {row.auto_approved ? " · 自动" : ""}
              </span>
            </div>
            {hostPending || cancellable ? (
            <div className="mt-3 flex flex-wrap gap-2 text-sm">
              {hostPending ? (
                <>
                  <button
                    type="button"
                    disabled={busy === row.id || (row.queue_ahead ?? 0) > 0}
                    onClick={() => act(row.id, "approve")}
                    className={btnPrimary}
                  >
                    通过
                  </button>
                  <button
                    type="button"
                    disabled={busy === row.id}
                    onClick={() => act(row.id, "reject")}
                    className={btnGhost}
                  >
                    拒绝
                  </button>
                  {(row.queue_ahead ?? 0) > 0 ? (
                    <span className="self-center text-xs text-muted">请先处理更早提交的申请</span>
                  ) : null}
                </>
              ) : null}
              {cancellable && (
                <button
                  type="button"
                  disabled={busy === row.id}
                  onClick={() => act(row.id, "cancel")}
                  className={btnGhost}
                >
                  取消
                </button>
              )}
            </div>
            ) : null}
          </article>
        );
      })}
    </div>
  );
}
