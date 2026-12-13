"use client";

import Link from "next/link";
import { AdminPage, actCls } from "@/components/admin-tabs";
import { FormEvent, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { api, ApiError } from "@/lib/api";
import { btnPrimary, fieldClass } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import type { Announcement } from "@/lib/types";

export default function AdminAnnouncementsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Announcement[]>([]);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [pinned, setPinned] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  function load() {
    api<Announcement[]>("/api/v1/announcements").then(setRows).catch((err) => setError(err.message));
  }

  useEffect(() => {
    load();
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      const created = await api<Announcement>("/api/v1/announcements", {
        method: "POST",
        body: JSON.stringify({ title, body, pinned }),
      });
      setRows((prev) => [created, ...prev].sort((a, b) => Number(b.pinned) - Number(a.pinned)));
      setTitle("");
      setBody("");
      setPinned(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "发布失败");
    } finally {
      setPending(false);
    }
  }

  async function togglePin(item: Announcement) {
    setError(null);
    let updated: Announcement;
    try {
      updated = await api<Announcement>(`/api/v1/announcements/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ pinned: !item.pinned }),
      });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "操作失败");
      return;
    }
    setRows((prev) =>
      prev
        .map((row) => (row.id === updated.id ? updated : row))
        .sort((a, b) => Number(b.pinned) - Number(a.pinned)),
    );
  }

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">公告（{rows.length}）</h1>
      <form onSubmit={onSubmit} className="space-y-4 border border-line bg-surface p-5">
        <label className="block text-sm">
          标题
          <input required className={fieldClass} value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="block text-sm">
          正文
          <textarea required rows={8} className={fieldClass} value={body} onChange={(e) => setBody(e.target.value)} />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} />
          置顶
        </label>
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        <button disabled={pending} className={btnPrimary}>
          {pending ? "发布中" : "发布"}
        </button>
      </form>
      {rows.length === 0 ? <p className="text-sm text-muted">还没有公告</p> : null}
      <ul className="border border-line bg-surface empty:hidden">
        {rows.map((row) => (
          <li key={row.id} className="flex items-start justify-between gap-4 border-b border-line px-4 py-3 text-sm last:border-b-0">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                {row.pinned ? <span className="shrink-0 text-xs text-accent">置顶</span> : null}
                <Link href={`/announcements/${row.id}`} className="font-medium hover:text-accent">{row.title}</Link>
              </div>
              <p className="mt-1 text-xs text-muted">{formatDateTime(row.created_at)}</p>
            </div>
            <button type="button" className={`${actCls} shrink-0`} onClick={() => void togglePin(row)}>
              {row.pinned ? "取消置顶" : "置顶"}
            </button>
          </li>
        ))}
      </ul>
    </AdminPage>
  );
}
