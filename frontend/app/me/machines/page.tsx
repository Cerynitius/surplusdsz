"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { btnPrimary } from "@/lib/cn";
import { KIND_LABEL, type Machine } from "@/lib/types";

export default function MyMachinesPage() {
  const [machines, setMachines] = useState<Machine[]>([]);

  useEffect(() => {
    api<Machine[]>("/api/v1/machines?mine=true").then(setMachines);
  }, []);

  return (
    <div>
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-xl font-semibold">机器</h1>
        <Link href="/me/machines/new" className={btnPrimary}>
          上架
        </Link>
      </div>
      {machines.length === 0 ? (
        <p className="mt-6 text-sm text-muted">暂无机器</p>
      ) : (
        <ul className="mt-6 border border-line bg-white">
          {machines.map((machine) => (
            <li
              key={machine.id}
              className="flex items-center justify-between border-b border-line px-4 py-3 last:border-b-0"
            >
              <div>
                <div className="font-medium">{machine.name}</div>
                <div className="text-sm text-muted">
                  {KIND_LABEL[machine.kind]} · {machine.is_active ? "已上架" : "已下架"} ·{" "}
                  {machine.auto_approve ? "自动通过" : "需审批"}
                </div>
              </div>
              <Link href={`/me/machines/${machine.id}`} className="text-sm text-accent">
                编辑
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
