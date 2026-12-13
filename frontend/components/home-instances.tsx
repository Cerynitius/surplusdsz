"use client";

import Link from "next/link";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { STATUS_LABEL, mib, specLine } from "@/lib/instances";
import type { Instance } from "@/lib/types";

const SHOW = 6;

export function HomeInstances({ rows, error }: { rows: Instance[] | null; error: string | null }) {
  const running = rows?.filter((i) => i.status === "running").length ?? 0;
  return (
    <section>
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-base font-medium">
          我的实例
          {rows && rows.length ? (
            <span className="ml-2 text-sm font-normal text-muted">
              {rows.length} 个，{running} 个运行中
            </span>
          ) : null}
        </h2>
        <Link href="/instances" className="text-sm text-accent">
          全部
        </Link>
      </div>
      <div className="border border-line bg-surface">
        {error ? (
          <p className="px-4 py-6 text-sm text-danger">{error}</p>
        ) : rows === null ? (
          <p className="px-4 py-6 text-sm text-muted">加载中</p>
        ) : rows.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">
            还没有实例。
            <Link href="/instances/new" className="text-accent">
              开一个
            </Link>
          </p>
        ) : (
          <ul>
            {rows.slice(0, SHOW).map((inst) => {
              const u = inst.usage;
              return (
                <li key={inst.id} className="border-b border-line last:border-b-0">
                  <Link href={`/instances/${inst.id}`} className="block px-4 py-3 hover:bg-canvas">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="font-medium">{inst.name}</span>
                      <span
                        className={cn(
                          "px-1.5 text-xs leading-5",
                          inst.status === "running"
                            ? "bg-accent text-white"
                            : inst.status === "error"
                              ? "bg-danger text-white"
                              : "border border-line text-muted",
                        )}
                      >
                        {STATUS_LABEL[inst.status]}
                        {inst.status === "running" && inst.gpu_mode === "none" ? " · 无卡模式" : ""}
                      </span>
                      <span className="text-xs text-muted">
                        {inst.machine_name}
                        {inst.access === "shared" ? ` · ${inst.owner_name ?? "他人"} 共享给你` : ""}
                      </span>
                    </div>
                    <div className="mt-1 text-sm text-muted">{specLine(inst.spec)}</div>
                    {inst.status === "running" && u ? (
                      <div className="mt-1 text-xs text-muted">
                        现在 CPU {(u.cpu_pct.now / 100).toFixed(1)}/{inst.spec.cpus} 线程 · 内存 {u.mem_gb.now.toFixed(1)}/
                        {inst.spec.mem_gb} GB
                        {inst.alloc?.gpus.length ? ` · 显存 ${mib(u.gpu_mem_mib.now)} · GPU ${u.gpu_sm_pct.now.toFixed(0)}%` : ""}
                      </div>
                    ) : null}
                    {inst.status === "running" && inst.stop_at ? (
                      <div className="mt-1 text-xs text-muted">{formatDateTime(inst.stop_at)} 自动关机</div>
                    ) : null}
                    {inst.node_down_since ? (
                      <div className="mt-1 text-xs text-danger">
                        节点从 {formatDateTime(inst.node_down_since)} 起连不上，状态可能是旧的
                      </div>
                    ) : null}
                    {inst.note ? <div className="mt-1 text-xs text-danger">{inst.note}</div> : null}
                  </Link>
                </li>
              );
            })}
            {rows.length > SHOW ? (
              <li>
                <Link href="/instances" className="block px-4 py-2.5 text-sm text-accent hover:bg-canvas">
                  还有 {rows.length - SHOW} 个
                </Link>
              </li>
            ) : null}
          </ul>
        )}
      </div>
    </section>
  );
}
