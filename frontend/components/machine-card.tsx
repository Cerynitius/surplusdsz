"use client";

import { useRouter } from "next/navigation";
import { KIND_LABEL, envLine, specLine, type Machine } from "@/lib/types";
import { formatDateTime } from "@/lib/format";

const COLS = "grid min-w-[760px] grid-cols-[1.2fr_1.2fr_1.1fr_0.8fr_0.7fr_0.9fr_0.7fr]";

export function MachineTable({ machines }: { machines: Machine[] }) {
  const router = useRouter();

  if (machines.length === 0) {
    return <p className="text-sm text-muted">暂无机器</p>;
  }

  return (
    <div className="overflow-x-auto border border-line bg-white">
      <div className={`${COLS} border-b border-line bg-[#fafafa] text-sm text-muted`}>
        <div className="px-4 py-2.5">名称</div>
        <div className="px-4 py-2.5">规格</div>
        <div className="px-4 py-2.5">环境</div>
        <div className="px-4 py-2.5">位置</div>
        <div className="px-4 py-2.5">审批</div>
        <div className="px-4 py-2.5">空闲</div>
        <div className="px-4 py-2.5">所有者</div>
      </div>
      {machines.map((machine) => (
        <button
          key={machine.id}
          type="button"
          onClick={() => router.push(`/machines/${machine.id}`)}
          className={`${COLS} w-full border-b border-line text-left text-sm last:border-b-0 hover:bg-canvas`}
        >
          <span className="px-4 py-3">
            <span className="mr-2 text-xs text-muted">{KIND_LABEL[machine.kind]}</span>
            {machine.name}
          </span>
          <span className="px-4 py-3 text-muted">{specLine(machine)}</span>
          <span className="px-4 py-3 text-muted">{envLine(machine)}</span>
          <span className="px-4 py-3 text-muted">{machine.location || "—"}</span>
          <span className="px-4 py-3 text-muted">{machine.bookable === false ? "不开放预约" : machine.auto_approve ? "自动通过" : "需审批"}</span>
          <span className="px-4 py-3 text-muted">
            {machine.next_gap ? formatDateTime(machine.next_gap) : "—"}
          </span>
          <span className="px-4 py-3 text-muted">{machine.owner?.display_name || "—"}</span>
        </button>
      ))}
    </div>
  );
}
