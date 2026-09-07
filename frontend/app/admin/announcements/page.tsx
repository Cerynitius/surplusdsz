"use client";

import { FormEvent, useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { api, ApiError } from "@/lib/api";
import { btnGhost, btnPrimary, fieldClass } from "@/lib/cn";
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
    const updated = await api<Announcement>(`/api/v1/announcements/${item.id}`, {
      method: "PATCH",
      body: JSON.stringify({ pinned: !item.pinned }),
    });
    setRows((prev) =>
      prev
        .map((row) => (row.id === updated.id ? updated : row))
        .sort((a, b) => Number(b.pinned) - Number(a.pinned)),
    );
  }

  if (!user?.is_admin) {
    return <p className="text-muted">无权访问</p>;
  }

  return (
    <div className="space-y-8">
      <h1 className="text-xl font-semibold">公告</h1>
      <form onSubmit={onSubmit} className="space-y-4 border border-line bg-white p-5">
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
      <ul className="border border-line bg-white">
        {rows.map((row) => (
          <li key={row.id} className="flex items-start justify-between gap-4 border-b border-line px-4 py-3 last:border-b-0">
            <div>
              <div className="flex items-center gap-2">
                {row.pinned ? <span className="text-xs text-accent">置顶</span> : null}
                <span className="font-medium">{row.title}</span>
              </div>
              <p className="mt-1 text-xs text-muted">{formatDateTime(row.created_at)}</p>
            </div>
            <button type="button" className={btnGhost} onClick={() => void togglePin(row)}>
              {row.pinned ? "取消置顶" : "置顶"}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
