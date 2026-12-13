"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { MachineForm } from "@/components/machine-form";
import { NodeConfigForm } from "@/components/node-config-form";
import { api } from "@/lib/api";
import type { MachineDetail } from "@/lib/types";

export default function EditMachinePage() {
  const params = useParams<{ id: string }>();
  const { user } = useAuth();
  const [machine, setMachine] = useState<MachineDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<MachineDetail>(`/api/v1/machines/${params.id}`)
      .then(setMachine)
      .catch((err) => setError(err.message));
  }, [params.id]);

  if (error) return <p className="text-danger">{error}</p>;
  if (!machine || !user) return <p className="text-muted">加载中</p>;
  if (machine.owner_id !== user.id && !user.is_admin) {
    return (
      <p className="text-muted">
        只有机主能编辑这台机器。
        <Link href={`/machines/${machine.id}`} className="ml-2 text-accent">
          查看机器
        </Link>
      </p>
    );
  }

  return (
    <div>
      <p className="text-sm text-muted">
        <Link href="/me/machines" className="text-accent">
          我的机器
        </Link>
        {" · "}
        <Link href={`/machines/${machine.id}`} className="text-accent">
          查看机器页
        </Link>
      </p>
      <h1 className="mt-1 mb-6 text-xl font-semibold">{machine.name}</h1>
      <MachineForm machineId={machine.id} initial={machine} initialWindows={machine.windows} />
      {user?.is_admin ? (
        <NodeConfigForm machineId={machine.id} />
      ) : (
        <p className="mt-6 border border-line bg-surface p-5 text-sm text-muted">
          按量实例（装节点程序，成员随开随用）由管理员接入。需要的话<Link href="/tickets/new" className="text-accent">提交工单</Link>。
        </p>
      )}
    </div>
  );
}
