"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { btnGhost } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { mib } from "@/lib/instances";
import type { Machine, OndemandInfo } from "@/lib/types";

type NodeState = { info: OndemandInfo | null; error: string | null };

function Bar({ used }: { used: number }) {
  const pct = Math.max(0, Math.min(100, Math.round(used * 100)));
  return (
    <div className="h-1.5 w-full bg-canvas">
      <div className="h-full bg-accent" style={{ width: `${pct}%` }} />
    </div>
  );
}

function NodeCard({ machine, state }: { machine: Machine; state: NodeState | undefined }) {
  const info = state?.info ?? null;
  const cap = info?.node.capacity;
  const gpus = info?.node.gpus ?? [];
  const running = info?.node.instances.running ?? 0;
  return (
    <div className="border-b border-line last:border-b-0">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="min-w-0">
          <Link href={`/machines/${machine.id}`} className="font-medium hover:text-accent">
            {machine.name}
          </Link>
          <div className="mt-0.5 text-xs text-muted">
            {info ? info.node.cpu_model : machine.cpu_model}
            {machine.gpu_model ? ` · ${machine.gpu_count && machine.gpu_count > 1 ? `${machine.gpu_count}× ` : ""}${machine.gpu_model}` : ""}
          </div>
        </div>
        <Link href={`/instances/new?machine=${machine.id}`} className={btnGhost}>
          在这台开实例
        </Link>
      </div>

      {machine.node_down_since ? (
        <p className="px-4 pb-3 text-sm text-danger">
          节点程序从 {formatDateTime(machine.node_down_since)} 起连不上（{machine.node_error ?? "原因未知"}），暂时开不了实例。
        </p>
      ) : null}

      {!state ? (
        <p className="px-4 pb-4 text-sm text-muted">正在读取空闲资源</p>
      ) : state.error ? (
        <p className="px-4 pb-4 text-sm text-danger">读不到空闲资源：{state.error}</p>
      ) : cap ? (
        <div className="px-4 pb-4">
          <div className="grid grid-cols-1 gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
            <div>
              <div className="flex justify-between gap-2">
                <span className="text-muted">CPU 线程</span>
                <span>
                  空闲 {cap.cpus_total - cap.cpus_used} / {cap.cpus_total}
                </span>
              </div>
              <div className="mt-1.5">
                <Bar used={cap.cpus_total ? cap.cpus_used / cap.cpus_total : 0} />
              </div>
            </div>
            <div>
              <div className="flex justify-between gap-2">
                <span className="text-muted">内存</span>
                <span>
                  空闲 {Math.max(0, cap.mem_total_gb - cap.mem_used_gb)} / {cap.mem_total_gb} GB
                </span>
              </div>
              <div className="mt-1.5">
                <Bar used={cap.mem_total_gb ? cap.mem_used_gb / cap.mem_total_gb : 0} />
              </div>
            </div>
            <div className="flex items-start justify-between gap-2 sm:block">
              <span className="text-muted">整机实例</span>
              <span className="sm:mt-0.5 sm:block">{running} 个在运行</span>
            </div>
          </div>

          {gpus.length ? (
            <ul className="mt-4 border-t border-line">
              {gpus.map((g) => (
                <li key={g.uuid} className="border-b border-line py-2.5 text-sm last:border-b-0">
                  <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                    <span>
                      GPU {g.index}
                      <span className="ml-2 text-xs text-muted">
                        {g.name} · {mib(g.memory_mib)}
                      </span>
                    </span>
                    <span className="text-muted">
                      {g.whole_taken
                        ? "已被整卡占用"
                        : g.whole_card_free
                          ? "整卡空闲"
                          : [
                              `空闲显存 ${mib(g.free_mem_mib)}`,
                              `可分算力 ${g.free_sm_pct}%`,
                              g.external_mib >= 512 ? `平台外进程占 ${mib(g.external_mib)}` : null,
                              g.util_pct != null ? `利用率 ${g.util_pct}%` : null,
                              `${g.tenants} 个实例在用`,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                    </span>
                  </div>
                  <div className="mt-1.5">
                    <Bar used={g.used_frac} />
                  </div>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

export function HomeCompute({ machines, error }: { machines: Machine[] | null; error: string | null }) {
  const nodes = (machines ?? []).filter((m) => m.on_demand && m.is_active);
  const [states, setStates] = useState<Record<string, NodeState>>({});
  const key = nodes.map((m) => m.id).join(",");

  useEffect(() => {
    if (!key) return;
    let alive = true;
    const load = () => {
      for (const id of key.split(",")) {
        api<OndemandInfo>(`/api/v1/machines/${id}/ondemand`)
          .then((info) => alive && setStates((s) => ({ ...s, [id]: { info, error: null } })))
          .catch((e: Error) => alive && setStates((s) => ({ ...s, [id]: { info: null, error: e.message } })));
      }
    };
    load();
    const t = setInterval(load, 30000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [key]);

  return (
    <section>
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-base font-medium">按量实例 · 现在空闲</h2>
      </div>
      <div className="border border-line bg-surface">
        {machines === null && error ? (
          <p className="px-4 py-6 text-sm text-danger">{error}</p>
        ) : machines === null ? (
          <p className="px-4 py-6 text-sm text-muted">加载中</p>
        ) : nodes.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">目前没有开放按量实例的机器</p>
        ) : (
          nodes.map((m) => <NodeCard key={m.id} machine={m} state={states[m.id]} />)
        )}
      </div>
    </section>
  );
}
