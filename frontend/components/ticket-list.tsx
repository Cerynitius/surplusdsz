"use client";

import Link from "next/link";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/cn";
import { TICKET_CATEGORY_LABEL, TICKET_SCOPE_LABEL, TICKET_STATUS_LABEL, type Ticket } from "@/lib/types";

export function TicketList({ rows, empty, showCreator = true }: { rows: Ticket[]; empty: string; showCreator?: boolean }) {
  if (rows.length === 0) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ul className="border border-line bg-white">
      {rows.map((t) => (
        <li key={t.id} className="border-b border-line last:border-b-0">
          <Link href={`/tickets/${t.id}`} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm hover:bg-canvas">
            <div className="min-w-0">
              <div className="font-medium">{t.title}</div>
              <div className="mt-0.5 text-xs text-muted">
                {TICKET_CATEGORY_LABEL[t.category]}
                {showCreator ? ` · ${t.creator.display_name} 提交` : ""}
                {` · 交给${TICKET_SCOPE_LABEL[t.scope]}`}
                {t.assignee ? ` · ${t.assignee.display_name} 处理` : ""}
                {` · ${formatDateTime(t.updated_at)} 更新`}
              </div>
            </div>
            <span className={cn("px-1.5 text-xs leading-5",
              t.status === "open" ? "bg-[#c2410c] text-white" : t.status === "in_progress" ? "bg-accent text-white" : "border border-line text-muted")}>
              {TICKET_STATUS_LABEL[t.status]}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
