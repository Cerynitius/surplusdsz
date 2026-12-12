"use client";

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { btnPrimary } from "@/lib/cn";
import { ContactBlock } from "@/components/contact-block";
import { api } from "@/lib/api";
import { KIND_LABEL, type MachineDetail } from "@/lib/types";
import { formatDateTime } from "@/lib/format";

const MachineCalendar = dynamic(
  () => import("@/components/machine-calendar").then((mod) => mod.MachineCalendar),
  { ssr: false, loading: () => <p className="text-muted">加载中</p> },
);

export default function MachineDetailPage() {
  const params = useParams<{ id: string }>();
  const { user } = useAuth();
  const [machine, setMachine] = useState<MachineDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load() {
    api<MachineDetail>(`/api/v1/machines/${params.id}`)
      .then(setMachine)
      .catch((err) => setError(err.message));
  }

  useEffect(() => {
    load();
  }, [params.id]);

  if (error) return <p className="text-danger">{error}</p>;
  if (!machine || !user) return <p className="text-muted">加载中</p>;

  const isOwner = machine.owner_id === user.id;

  return (
    <div className="space-y-6">
      {machine.on_demand ? (
        <div className="flex flex-wrap items-center justify-between gap-4 border border-accent bg-white p-5">
          <div className="text-sm">
            <div className="font-medium">这台机器可以按量开实例</div>
            <div className="mt-1 text-muted">
              不用预约：随开随用，按开机时长扣积分。CPU {machine.price_cpu}/线程·时 · 内存 {machine.price_mem}/GB·时 · GPU{" "}
              {machine.price_gpu}/卡·时（可切 1/4、1/2 卡）
            </div>
          </div>
          <Link href={`/instances/new?machine=${machine.id}`} className={btnPrimary}>
            开实例
          </Link>
        </div>
      ) : null}
      <div className="border border-line bg-white p-6">
        <p className="text-sm text-muted">{KIND_LABEL[machine.kind]}</p>
        <h1 className="mt-1 text-xl font-semibold">{machine.name}</h1>
        <p className="mt-2 text-sm text-muted">
          {[
            machine.location,
            machine.owner ? (
              <Link key="owner" href={`/people/${machine.owner.id}`} className="text-accent">
                {machine.owner.display_name}
              </Link>
            ) : null,
            machine.auto_approve ? "自动通过" : "需审批",
            machine.next_gap ? `空闲 ${formatDateTime(machine.next_gap)}` : null,
          ]
            .filter(Boolean)
            .map((item, index) => (
              <span key={index}>
                {index > 0 ? " · " : null}
                {item}
              </span>
            ))}
        </p>
        {machine.owner && !isOwner ? (
          <div className="mt-4 border border-line px-4 py-3">
            <div className="mb-1 text-xs text-muted">联系</div>
            <ContactBlock person={machine.owner} empty="暂无" />
          </div>
        ) : null}
        <dl className="mt-5 grid gap-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-muted">CPU</dt>
            <dd>
              {machine.cpu_model} · {machine.cpu_cores} 核
            </dd>
          </div>
          <div>
            <dt className="text-muted">内存</dt>
            <dd>{machine.memory_gb} GB</dd>
          </div>
          <div>
            <dt className="text-muted">GPU</dt>
            <dd>{machine.gpu_model ? `${machine.gpu_model} × ${machine.gpu_count ?? 1}` : "—"}</dd>
          </div>
          <div>
            <dt className="text-muted">系统 / 磁盘</dt>
            <dd>
              {machine.os_name || "—"} · {machine.disk || "—"}
            </dd>
          </div>
          <div>
            <dt className="text-muted">类型</dt>
            <dd>{machine.is_vps ? "VPS" : "物理机"}</dd>
          </div>
          <div>
            <dt className="text-muted">CUDA</dt>
            <dd>
              {machine.has_cuda ? "有环境" : "无环境"}
              {machine.cuda_version ? ` · ${machine.cuda_version}` : ""}
            </dd>
          </div>
          <div>
            <dt className="text-muted">Python / Conda</dt>
            <dd>
              {machine.has_python ? "Python" : "无 Python"}
              {" · "}
              {machine.has_conda ? "Conda" : "无 Conda"}
            </dd>
          </div>
        </dl>
        {machine.notes ? <p className="mt-4 text-sm">{machine.notes}</p> : null}
        {machine.how_to_connect ? (
          <pre className="mt-4 overflow-x-auto bg-canvas p-4 text-sm whitespace-pre-wrap">
            {machine.how_to_connect}
          </pre>
        ) : null}
      </div>
      <MachineCalendar
        machine={machine}
        canBook={!isOwner}
        currentUserId={user.id}
        onCreated={load}
      />
    </div>
  );
}
