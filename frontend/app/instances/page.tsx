"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { btnGhost, btnPrimary, cn } from "@/lib/cn";
import { STATUS_LABEL, credits, gpuLabel, mib, specLine } from "@/lib/instances";
import type { Instance } from "@/lib/types";

export default function InstancesPage() {
  const [rows, setRows] = useState<Instance[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Instance[]>("/api/v1/instances").then(setRows).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  async function act(inst: Instance, path: string, body?: object) {
    setBusy(inst.id + path);
    setError(null);
    try {
      await api(`/api/v1/instances/${inst.id}/${path}`, { method: "POST", body: body ? JSON.stringify(body) : undefined });
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div>
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-xl font-semibold">我的实例</h1>
        <Link href="/instances/new" className={btnPrimary}>
          创建实例
        </Link>
      </div>
      <p className="mt-2 text-sm text-muted">开机才计费，关机后只保留系统盘和数据盘，CPU、内存、GPU 全部释放给别人用。</p>
      {error ? <p className="mt-4 text-sm text-danger">{error}</p> : null}
      {rows === null ? (
        <p className="mt-6 text-sm text-muted">加载中</p>
      ) : rows.length === 0 ? (
        <p className="mt-6 text-sm text-muted">还没有实例</p>
      ) : (
        <ul className="mt-6 border border-line bg-white">
          {rows.map((inst) => {
            const u = inst.usage;
            return (
              <li key={inst.id} className="flex flex-wrap items-center gap-4 border-b border-line px-4 py-3 last:border-b-0">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <Link href={`/instances/${inst.id}`} className="font-medium hover:text-accent">
                      {inst.name}
                    </Link>
                    <span
                      className={cn(
                        "px-1.5 text-xs leading-5",
                        inst.status === "running" ? "bg-accent text-white" : inst.status === "error" ? "bg-danger text-white" : "border border-line text-muted",
                      )}
                    >
                      {STATUS_LABEL[inst.status]}
                      {inst.status === "running" && inst.gpu_mode === "none" ? " · 无卡模式" : ""}
                    </span>
                    <span className="text-xs text-muted">{inst.machine_name}</span>
                    {inst.access === "shared" ? <span className="text-xs text-muted">· {inst.owner_name} 共享给你</span> : null}
                  </div>
                  <div className="mt-1 text-sm text-muted">{specLine(inst.spec)}</div>
                  {inst.status === "running" && u ? (
                    <div className="mt-1 text-xs text-muted">
                      CPU {(u.cpu_pct.now / 100).toFixed(1)}/{inst.spec.cpus} 线程 · 内存 {u.mem_gb.now.toFixed(1)}/{inst.spec.mem_gb} GB
                      {inst.alloc?.gpus.length ? ` · 显存 ${mib(u.gpu_mem_mib.now)} · GPU ${u.gpu_sm_pct.now.toFixed(0)}%` : ""}
                    </div>
                  ) : null}
                  {inst.note ? <div className="mt-1 text-xs text-danger">{inst.note}</div> : null}
                </div>
                {inst.access === "shared" ? (
                  <Link href={`/instances/${inst.id}`} className={btnGhost}>
                    连接信息
                  </Link>
                ) : (
                <>
                <div className="text-right text-sm">
                  <div>{inst.status === "running" ? `${credits(inst.hourly_rate, 3)} 积分/小时` : "未计费"}</div>
                  <div className="text-xs text-muted">累计 {credits(inst.total_cost)}</div>
                </div>
                <div className="flex gap-2">
                  {inst.status === "running" ? (
                    <button className={btnGhost} disabled={busy !== null} onClick={() => act(inst, "stop")}>
                      关机
                    </button>
                  ) : (
                    <>
                      <button className={btnPrimary} disabled={busy !== null} onClick={() => act(inst, "start", { gpu_mode: "normal" })}>
                        开机
                      </button>
                      {inst.spec.gpu.count > 0 ? (
                        <button className={btnGhost} disabled={busy !== null} onClick={() => act(inst, "start", { gpu_mode: "none" })} title={`不占 ${gpuLabel(inst.spec.gpu)}，只付 CPU 和内存`}>
                          无卡开机
                        </button>
                      ) : null}
                    </>
                  )}
                </div>
                </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
