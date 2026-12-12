"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { Series, SeriesPoint } from "@/lib/types";

const WINDOWS: [number, string][] = [
  [900, "15 分钟"],
  [3600, "1 小时"],
  [6 * 3600, "6 小时"],
];

function hhmm(ts: number) {
  const d = new Date(ts * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** One small line chart: value over time against a fixed ceiling (the instance's limit). */
function Chart({
  title,
  points,
  pick,
  max,
  fmt,
  from,
  to,
}: {
  title: string;
  points: SeriesPoint[];
  pick: (p: SeriesPoint) => number;
  max: number;
  fmt: (v: number) => string;
  from: number;
  to: number;
}) {
  const W = 320;
  const H = 90;
  const top = Math.max(max, ...points.map(pick), 1e-9);
  const x = (ts: number) => ((ts - from) / Math.max(1, to - from)) * W;
  const y = (v: number) => H - (v / top) * H;
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(p.ts).toFixed(1)},${y(pick(p)).toFixed(1)}`).join("");
  const area = points.length ? `${line}L${x(points[points.length - 1].ts).toFixed(1)},${H}L${x(points[0].ts).toFixed(1)},${H}Z` : "";
  const last = points.length ? pick(points[points.length - 1]) : 0;
  const peak = points.length ? Math.max(...points.map(pick)) : 0;
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span>{title}</span>
        <span className="text-muted">
          现在 {fmt(last)} · 峰值 {fmt(peak)} · 上限 {fmt(max)}
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="mt-1 h-24 w-full bg-canvas" role="img" aria-label={title}>
        {max < top ? <line x1={0} x2={W} y1={y(max)} y2={y(max)} className="stroke-ink" strokeDasharray="3 3" strokeWidth={0.8} /> : null}
        <path d={area} className="fill-accent" opacity={0.15} />
        <path d={line} className="stroke-accent" fill="none" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
      </svg>
      <div className="flex justify-between text-xs text-muted">
        <span>{hhmm(from)}</span>
        <span>{hhmm(to)}</span>
      </div>
    </div>
  );
}

export function UsageCharts({ iid, hasGpu, running }: { iid: string; hasGpu: boolean; running: boolean }) {
  const [win, setWin] = useState(3600);
  const [s, setS] = useState<Series | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    const load = () =>
      api<Series>(`/api/v1/instances/${iid}/series?window_s=${win}`)
        .then((r) => live && (setS(r), setError(null)))
        .catch((e) => live && setError(e.message));
    load();
    const t = running ? setInterval(load, 15000) : undefined;
    return () => {
      live = false;
      if (t) clearInterval(t);
    };
  }, [iid, win, running]);

  const to = Date.now() / 1000;
  const from = to - win;
  const pts = s?.points ?? [];
  return (
    <section className="border border-line bg-white p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-medium">监控</h2>
        <div className="flex gap-1 text-sm">
          {WINDOWS.map(([w, label]) => (
            <button key={w} className={cn("px-2 py-0.5", w === win ? "bg-ink text-white" : "text-muted hover:text-ink")} onClick={() => setWin(w)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
      {!pts.length ? (
        <p className="mt-3 text-sm text-muted">{running ? "刚开机，采样中（每 10 秒一次）" : "开机后这里显示 CPU、内存、显存和 GPU 算力随时间的变化（保留最近 6 小时）"}</p>
      ) : (
        <div className="mt-4 grid gap-6 md:grid-cols-2">
          <Chart title="CPU（线程）" points={pts} pick={(p) => p.cpu_pct / 100} max={s?.limits.cpus ?? 1} fmt={(v) => v.toFixed(1)} from={from} to={to} />
          <Chart title="内存" points={pts} pick={(p) => p.mem_gb} max={s?.limits.mem_gb ?? 1} fmt={(v) => `${v.toFixed(1)} GB`} from={from} to={to} />
          {hasGpu ? (
            <>
              <Chart
                title="显存"
                points={pts}
                pick={(p) => p.gpu_mem_mib / 1024}
                max={(s?.limits.gpu_mem_mib ?? 0) / 1024 || Math.max(1, ...pts.map((p) => p.gpu_mem_mib / 1024))}
                fmt={(v) => `${v.toFixed(1)} GB`}
                from={from}
                to={to}
              />
              <Chart title="GPU 算力" points={pts} pick={(p) => p.gpu_sm_pct} max={100} fmt={(v) => `${v.toFixed(0)}%`} from={from} to={to} />
            </>
          ) : null}
        </div>
      )}
      <p className="mt-3 text-xs text-muted">CPU 超过上限的部分是核调度气球临时借来的空闲线程，不额外计费。</p>
    </section>
  );
}
