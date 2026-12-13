"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Announcement } from "@/lib/types";

export default function AnnouncementsPage() {
  const [rows, setRows] = useState<Announcement[]>([]);

  useEffect(() => {
    api<Announcement[]>("/api/v1/announcements").then(setRows).catch(() => setRows([]));
  }, []);

  return (
    <div>
      <h1 className="text-xl font-semibold">公告</h1>
      <div className="mt-6 border border-line bg-surface">
        {rows.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">暂无公告</p>
        ) : (
          rows.map((item) => (
            <Link
              key={item.id}
              href={`/announcements/${item.id}`}
              className="block border-b border-line px-4 py-4 last:border-b-0 hover:bg-canvas"
            >
              <div className="flex items-center gap-2">
                {item.pinned ? <span className="text-xs text-accent">置顶</span> : null}
                <h2 className="font-medium">{item.title}</h2>
              </div>
              <p className="mt-1 text-xs text-muted">{formatDateTime(item.created_at)}</p>
              <p className="mt-2 line-clamp-3 text-sm text-muted whitespace-pre-wrap">{item.body}</p>
            </Link>
          ))
        )}
      </div>
    </div>
  );
}
