"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { MachineTable } from "@/components/machine-card";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { KIND_LABEL, type Announcement, type Machine, type MachineKind } from "@/lib/types";

const FILTERS: Array<{ id: "all" | MachineKind; label: string }> = [
  { id: "all", label: "全部" },
  { id: "cpu", label: KIND_LABEL.cpu },
  { id: "gpu", label: KIND_LABEL.gpu },
  { id: "mixed", label: KIND_LABEL.mixed },
];

export default function HomePage() {
  const [kind, setKind] = useState<"all" | MachineKind>("all");
  const [machines, setMachines] = useState<Machine[]>([]);
  const [announcements, setAnnouncements] = useState<Announcement[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Announcement[]>("/api/v1/announcements?limit=8")
      .then(setAnnouncements)
      .catch(() => setAnnouncements([]));
  }, []);

  useEffect(() => {
    const query = kind === "all" ? "" : `?kind=${kind}`;
    api<Machine[]>(`/api/v1/machines${query}`)
      .then(setMachines)
      .catch((err) => setError(err.message));
  }, [kind]);

  return (
    <div className="space-y-8">
      {announcements.length > 0 ? (
        <div className="border border-line bg-white">
          <div className="flex items-center justify-between border-b border-line px-4 py-2 text-sm">
            <span className="text-muted">公告</span>
            <Link href="/announcements" className="text-accent">
              全部
            </Link>
          </div>
          <ul>
            {announcements.slice(0, 3).map((item) => (
              <li key={item.id} className="border-b border-line last:border-b-0">
                <Link href={`/announcements/${item.id}`} className="flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-canvas">
                  {item.pinned ? <span className="text-xs text-accent">置顶</span> : null}
                  <span className="truncate">{item.title}</span>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-base font-medium">公告</h2>
          <Link href="/announcements" className="text-sm text-accent">
            全部
          </Link>
        </div>
        <div className="border border-line bg-white">
          {announcements.length === 0 ? (
            <p className="px-4 py-6 text-sm text-muted">暂无公告</p>
          ) : (
            announcements.map((item) => (
              <Link
                key={item.id}
                href={`/announcements/${item.id}`}
                className="block border-b border-line px-4 py-4 last:border-b-0 hover:bg-canvas"
              >
                <div className="flex items-center gap-2">
                  {item.pinned ? <span className="text-xs text-accent">置顶</span> : null}
                  <h3 className="font-medium">{item.title}</h3>
                </div>
                <p className="mt-2 line-clamp-2 text-sm text-muted whitespace-pre-wrap">{item.body}</p>
              </Link>
            ))
          )}
        </div>
      </section>

      <section>
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-xl font-semibold">目录</h1>
          <div className="flex border border-line bg-white text-sm">
            {FILTERS.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setKind(item.id)}
                className={cn(
                  "px-3 py-1.5",
                  kind === item.id ? "bg-accent text-white" : "text-muted hover:text-ink",
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
        {error ? <p className="text-danger">{error}</p> : <MachineTable machines={machines} />}
      </section>
    </div>
  );
}
