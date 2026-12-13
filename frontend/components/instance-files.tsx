"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, api } from "@/lib/api";
import { btnGhost } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";

// files go to the instance's data disk (/root/data) in chunks through the platform and its node
// (backend /instances/{id}/files, node surplus_node/files.py); works while the instance is off
const CHUNK = 8 << 20;
const RETRIES = 4;

type Entry = { name: string; kind: "dir" | "file" | "link" | "other"; size: number | null; mtime: number };
type Listing = { path: string; entries: Entry[]; truncated: boolean; free_bytes: number; total_bytes: number };
type Upload = { key: string; path: string; size: number; sent: number; state: "waiting" | "sending" | "done" | "error" | "cancelled"; msg?: string; started?: number };

function size(b: number) {
  if (b >= 1 << 30) return `${(b / (1 << 30)).toFixed(1)} GB`;
  if (b >= 1 << 20) return `${(b / (1 << 20)).toFixed(1)} MB`;
  if (b >= 1 << 10) return `${(b / (1 << 10)).toFixed(0)} KB`;
  return `${b} B`;
}

function join(dir: string, name: string) {
  return [dir, name].filter(Boolean).join("/");
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function InstanceFiles({ iid }: { iid: string }) {
  const [path, setPath] = useState("");
  const [listing, setListing] = useState<Listing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [drag, setDrag] = useState(false);
  const cancelled = useRef(new Set<string>());
  const busy = uploads.some((u) => u.state === "sending" || u.state === "waiting");

  const load = useCallback(
    (p: string) => {
      api<Listing>(`/api/v1/instances/${iid}/files?path=${encodeURIComponent(p)}`)
        .then((l) => {
          setListing(l);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    },
    [iid],
  );
  useEffect(() => load(path), [load, path]);

  useEffect(() => {
    if (!busy) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [busy]);

  const patch = (key: string, p: Partial<Upload>) =>
    setUploads((us) => us.map((u) => (u.key === key ? { ...u, ...p } : u)));

  async function sendOne(u: Upload, file: File) {
    let overwrite = false;
    let offset = 0;
    patch(u.key, { state: "sending", started: Date.now() });
    while (true) {
      if (cancelled.current.has(u.key)) {
        await api(`/api/v1/instances/${iid}/files/upload?path=${encodeURIComponent(u.path)}`, { method: "DELETE" }).catch(() => {});
        patch(u.key, { state: "cancelled" });
        return;
      }
      const end = Math.min(offset + CHUNK, file.size);
      const q = `path=${encodeURIComponent(u.path)}&offset=${offset}&total=${file.size}&overwrite=${overwrite}`;
      let res: { received: number; done: boolean } | null = null;
      for (let attempt = 0; ; attempt++) {
        try {
          res = await api(`/api/v1/instances/${iid}/files?${q}`, {
            method: "PUT",
            headers: { "Content-Type": "application/octet-stream" },
            body: file.slice(offset, end),
          });
          break;
        } catch (e) {
          const err = e as ApiError;
          if (offset === 0 && err.status === 409 && !overwrite && /同名文件/.test(err.message)) {
            if (window.confirm(`/root/data/${u.path} 已经存在，覆盖它吗？`)) {
              overwrite = true;
              attempt = -1;
              continue;
            }
            patch(u.key, { state: "cancelled", msg: "已存在，没有覆盖" });
            return;
          }
          // network errors and 5xx (node busy, relay hiccup) are retried; 4xx are final
          const retry = !err.status || err.status >= 500;
          if (!retry || attempt >= RETRIES) {
            patch(u.key, { state: "error", msg: err.message });
            return;
          }
          await sleep(1000 * 2 ** attempt);
        }
      }
      offset = end;
      patch(u.key, { sent: offset });
      if (res?.done) break;
    }
    patch(u.key, { state: "done", sent: file.size });
  }

  async function start(files: { file: File; rel: string }[]) {
    if (!files.length) return;
    const stamp = Date.now();
    const batch = files.map((f, i) => ({
      u: { key: `${stamp}-${i}`, path: join(path, f.rel), size: f.file.size, sent: 0, state: "waiting" as const },
      file: f.file,
    }));
    setUploads((us) => [...us.filter((x) => x.state !== "done" && x.state !== "cancelled"), ...batch.map((b) => b.u)]);
    for (const b of batch) {
      if (cancelled.current.has(b.u.key)) {
        patch(b.u.key, { state: "cancelled" });
        continue;
      }
      await sendOne(b.u, b.file);
      load(path);
    }
  }

  function pick(list: FileList | null) {
    if (!list) return;
    const files = Array.from(list).map((f) => ({ file: f, rel: f.webkitRelativePath || f.name }));
    void start(files);
  }

  const crumbs = path ? path.split("/") : [];

  return (
    <section
      className={`border bg-surface p-6 ${drag ? "border-accent" : "border-line"}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDrag(true);
      }}
      onDragLeave={() => setDrag(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDrag(false);
        pick(e.dataTransfer.files);
      }}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="font-medium">数据盘文件</h2>
        <div className="flex gap-2">
          <label className={btnGhost + " cursor-pointer"}>
            上传文件
            <input type="file" multiple className="hidden" onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />
          </label>
          <label className={btnGhost + " cursor-pointer"}>
            上传文件夹
            <input
              type="file"
              className="hidden"
              // eslint-disable-next-line @typescript-eslint/no-explicit-any
              {...({ webkitdirectory: "", directory: "" } as any)}
              onChange={(e) => { pick(e.target.files); e.target.value = ""; }}
            />
          </label>
        </div>
      </div>
      <p className="mt-1 text-xs text-muted">
        传到当前目录，也可以把文件拖到这里。关机状态也能传。经公网域名上传受中转服务器带宽限制，大文件在校园网里用内网地址打开平台上传会快得多。
        {listing ? ` 数据盘剩余 ${size(listing.free_bytes)} / ${size(listing.total_bytes)}。` : ""}
      </p>

      <div className="mt-3 text-sm">
        <button className="text-accent" onClick={() => setPath("")}>/root/data</button>
        {crumbs.map((c, i) => (
          <span key={i}>
            <span className="text-muted"> / </span>
            <button className="text-accent" onClick={() => setPath(crumbs.slice(0, i + 1).join("/"))}>{c}</button>
          </span>
        ))}
      </div>

      {error ? <p className="mt-2 text-sm text-danger">{error}</p> : null}

      {uploads.length ? (
        <ul className="mt-3 space-y-2 text-sm">
          {uploads.map((u) => {
            const pct = u.size ? Math.round((u.sent / u.size) * 100) : 100;
            const secs = u.started ? (Date.now() - u.started) / 1000 : 0;
            const rate = secs > 1 && u.state === "sending" ? ` · ${size(u.sent / secs)}/s` : "";
            return (
              <li key={u.key}>
                <div className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 truncate">{u.path}</span>
                  <span className="shrink-0 text-xs text-muted">
                    {u.state === "done" ? `完成 · ${size(u.size)}`
                      : u.state === "error" ? <span className="text-danger">失败：{u.msg}</span>
                      : u.state === "cancelled" ? (u.msg ?? "已取消")
                      : u.state === "waiting" ? "排队中"
                      : `${size(u.sent)} / ${size(u.size)} · ${pct}%${rate}`}
                    {u.state === "sending" || u.state === "waiting" ? (
                      <button className="ml-2 text-accent" onClick={() => cancelled.current.add(u.key)}>取消</button>
                    ) : null}
                  </span>
                </div>
                {u.state === "sending" ? (
                  <div className="mt-1 h-1 w-full bg-canvas">
                    <div className="h-full bg-accent" style={{ width: `${pct}%` }} />
                  </div>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}

      {listing ? (
        <div className="mt-3 max-h-80 overflow-y-auto border-t border-line">
          {listing.entries.length === 0 ? <p className="py-3 text-sm text-muted">这个目录是空的</p> : null}
          {listing.entries.map((e) => (
            <div key={e.name} className="flex items-baseline justify-between gap-3 border-b border-line py-1.5 text-sm last:border-b-0">
              {e.kind === "dir" ? (
                <button className="min-w-0 truncate text-left text-accent" onClick={() => setPath(join(path, e.name))}>
                  {e.name}/
                </button>
              ) : (
                <span className="min-w-0 truncate">{e.name}{e.kind === "link" ? "（链接）" : ""}</span>
              )}
              <span className="shrink-0 text-xs text-muted">
                {e.size !== null ? `${size(e.size)} · ` : ""}
                {formatDateTime(new Date(e.mtime * 1000))}
              </span>
            </div>
          ))}
          {listing.truncated ? <p className="py-2 text-xs text-muted">只列出前 2000 项</p> : null}
        </div>
      ) : null}
    </section>
  );
}
