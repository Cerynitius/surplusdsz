"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import type { Announcement } from "@/lib/types";

export default function AnnouncementDetailPage() {
  const params = useParams<{ id: string }>();
  const [item, setItem] = useState<Announcement | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Announcement>(`/api/v1/announcements/${params.id}`)
      .then(setItem)
      .catch((err) => setError(err.message));
  }, [params.id]);

  if (error) return <p className="text-danger">{error}</p>;
  if (!item) return <p className="text-muted">加载中</p>;

  return (
    <article className="border border-line bg-surface p-6">
      <p className="text-sm">
        <Link href="/announcements" className="text-accent">
          公告
        </Link>
      </p>
      <div className="mt-3 flex items-center gap-2">
        {item.pinned ? <span className="text-xs text-accent">置顶</span> : null}
        <h1 className="text-xl font-semibold">{item.title}</h1>
      </div>
      <p className="mt-2 text-xs text-muted">{formatDateTime(item.created_at)}</p>
      <div className="mt-6 text-sm leading-7 whitespace-pre-wrap">{item.body}</div>
    </article>
  );
}
