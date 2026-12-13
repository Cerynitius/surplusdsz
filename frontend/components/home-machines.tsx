"use client";

import Link from "next/link";
import { useState } from "react";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { KIND_LABEL, envLine, specLine, type Machine, type MachineKind } from "@/lib/types";

const FILTERS: Array<{ id: "all" | MachineKind; label: string }> = [
  { id: "all", label: "全部" },
  { id: "cpu", label: KIND_LABEL.cpu },
  { id: "gpu", label: KIND_LABEL.gpu },
  { id: "mixed", label: KIND_LABEL.mixed },
];

const COLS = "md:grid md:grid-cols-[1.3fr_1.5fr_1fr_0.9fr_1fr]";

function howToUse(m: Machine): { text: string; danger: boolean } {
  if (m.on_demand) {
    if (m.node_down_since) return { text: `按量实例 · 节点连不上（${formatDateTime(m.node_down_since)} 起）`, danger: true };
    return { text: "按量实例，随开随用", danger: false };
  }
  if (m.bookable === false) return { text: "不开放预约", danger: false };
  return { text: m.auto_approve ? "预约，自动通过" : "预约，需机主审批", danger: false };
}

export function HomeMachines({ machines, error }: { machines: Machine[] | null; error: string | null }) {
  const [kind, setKind] = useState<"all" | MachineKind>("all");
  const rows = (machines ?? []).filter((m) => kind === "all" || m.kind === kind);

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-medium">
          机器目录
          {machines ? <span className="ml-2 text-sm font-normal text-muted">{machines.length} 台</span> : null}
        </h2>
        <div className="flex border border-line bg-surface text-sm">
          {FILTERS.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setKind(item.id)}
              className={cn("px-3 py-1.5", kind === item.id ? "bg-accent text-white" : "text-muted hover:text-ink")}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
      <div className="border border-line bg-surface">
        <div className={cn("hidden border-b border-line text-sm text-muted", COLS)}>
          <div className="px-4 py-2.5">名称</div>
          <div className="px-4 py-2.5">规格</div>
          <div className="px-4 py-2.5">怎么用</div>
          <div className="px-4 py-2.5">最近空闲</div>
          <div className="px-4 py-2.5">机主 · 位置</div>
        </div>
        {error ? (
          <p className="px-4 py-6 text-sm text-danger">{error}</p>
        ) : machines === null ? (
          <p className="px-4 py-6 text-sm text-muted">加载中</p>
        ) : rows.length === 0 ? (
          <p className="px-4 py-6 text-sm text-muted">
            {machines.length === 0 ? "还没有机器上架" : "这一类还没有机器"}
          </p>
        ) : (
          rows.map((m) => {
            const how = howToUse(m);
            return (
              <Link
                key={m.id}
                href={`/machines/${m.id}`}
                className={cn("block border-b border-line px-4 py-3 text-sm last:border-b-0 hover:bg-canvas md:px-0 md:py-0", COLS)}
              >
                <div className="md:px-4 md:py-3">
                  <span className="mr-2 text-xs text-muted">{KIND_LABEL[m.kind]}</span>
                  <span className="font-medium">{m.name}</span>
                </div>
                <div className="mt-1 text-muted md:mt-0 md:px-4 md:py-3">
                  <div>{specLine(m)}</div>
                  <div className="text-xs">{envLine(m)}</div>
                </div>
                <div className={cn("mt-1 md:mt-0 md:px-4 md:py-3", how.danger ? "text-danger" : "text-muted")}>{how.text}</div>
                {m.on_demand ? (
                  <div className="hidden text-muted md:block md:px-4 md:py-3">随时，见上方空闲资源</div>
                ) : (
                  <div className="mt-1 text-muted md:mt-0 md:px-4 md:py-3">
                    <span className="md:hidden">最近空闲：</span>
                    {m.bookable === false ? "—" : m.next_gap ? formatDateTime(m.next_gap) : "两周内没有空闲时段"}
                  </div>
                )}
                <div className="mt-1 text-xs text-muted md:mt-0 md:px-4 md:py-3 md:text-sm">
                  {m.owner?.display_name ?? "—"}
                  {m.location ? ` · ${m.location}` : ""}
                </div>
              </Link>
            );
          })
        )}
      </div>
    </section>
  );
}
