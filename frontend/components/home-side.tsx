"use client";

import Link from "next/link";
import { cn } from "@/lib/cn";
import { formatDateTime, formatRange, parseInstant } from "@/lib/format";
import { STATUS_LABEL, type Announcement, type Booking, type TodoSummary } from "@/lib/types";

function Head({ title, href, link }: { title: string; href: string; link: string }) {
  return (
    <div className="mb-3 flex items-baseline justify-between gap-3">
      <h2 className="text-base font-medium">{title}</h2>
      <Link href={href} className="text-sm text-accent">
        {link}
      </Link>
    </div>
  );
}

export function HomeTodo({ summary }: { summary: TodoSummary | null }) {
  const rows: Array<{ label: string; n: number | undefined }> = [
    { label: "待我处理的工单", n: summary?.todo_tickets },
    { label: "待我审批的预约", n: summary?.pending_bookings },
    { label: "我提交、还没结的工单", n: summary?.mine_active },
  ];
  return (
    <section>
      <Head title="待办" href="/me/inbox" link="去处理" />
      <ul className="border border-line bg-surface">
        {rows.map((r) => (
          <li key={r.label} className="border-b border-line last:border-b-0">
            <Link href="/me/inbox" className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm hover:bg-canvas">
              <span className="text-muted">{r.label}</span>
              <span className={cn("tabular-nums", r.n ? "font-medium text-accent" : "text-muted")}>
                {r.n === undefined ? "…" : r.n}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function HomeBookings({ rows }: { rows: Booking[] | null }) {
  const now = Date.now();
  const upcoming = (rows ?? [])
    .filter((b) => (b.status === "pending" || b.status === "approved") && parseInstant(b.end_at).getTime() > now)
    .sort((a, b) => parseInstant(a.start_at).getTime() - parseInstant(b.start_at).getTime());
  return (
    <section>
      <Head title="我的预约" href="/me/bookings" link="全部" />
      <div className="border border-line bg-surface">
        {rows === null ? (
          <p className="px-4 py-4 text-sm text-muted">加载中</p>
        ) : upcoming.length === 0 ? (
          <p className="px-4 py-4 text-sm text-muted">没有进行中或待开始的预约</p>
        ) : (
          <ul>
            {upcoming.slice(0, 4).map((b) => {
              const live = b.status === "approved" && parseInstant(b.start_at).getTime() <= now;
              return (
                <li key={b.id} className="border-b border-line last:border-b-0">
                  <Link href={`/machines/${b.machine_id}`} className="block px-4 py-2.5 text-sm hover:bg-canvas">
                    <div className="flex items-center justify-between gap-3">
                      <span className="truncate font-medium">{b.machine_name ?? "机器"}</span>
                      <span className={cn("shrink-0 text-xs", live ? "text-accent" : "text-muted")}>
                        {live ? "进行中" : STATUS_LABEL[b.status]}
                        {b.status === "pending" && b.queue_ahead ? ` · 前面 ${b.queue_ahead} 个` : ""}
                      </span>
                    </div>
                    <div className="mt-0.5 text-xs text-muted">{formatRange(b.start_at, b.end_at)}</div>
                  </Link>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}

export function HomeAnnouncements({ rows }: { rows: Announcement[] | null }) {
  return (
    <section>
      <Head title="公告" href="/announcements" link="全部" />
      <div className="border border-line bg-surface">
        {rows === null ? (
          <p className="px-4 py-4 text-sm text-muted">加载中</p>
        ) : rows.length === 0 ? (
          <p className="px-4 py-4 text-sm text-muted">暂无公告</p>
        ) : (
          <ul>
            {rows.slice(0, 4).map((a) => (
              <li key={a.id} className="border-b border-line last:border-b-0">
                <Link href={`/announcements/${a.id}`} className="block px-4 py-2.5 text-sm hover:bg-canvas">
                  <div className="flex items-center gap-2">
                    {a.pinned ? <span className="shrink-0 text-xs text-accent">置顶</span> : null}
                    <span className="truncate font-medium">{a.title}</span>
                  </div>
                  <div className="mt-0.5 text-xs text-muted">{formatDateTime(a.created_at)}</div>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
