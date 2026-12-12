"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { MachineForm } from "@/components/machine-form";
import { NodeConfigForm } from "@/components/node-config-form";
import { api } from "@/lib/api";
import type { MachineDetail } from "@/lib/types";

export default function EditMachinePage() {
  const params = useParams<{ id: string }>();
  const [machine, setMachine] = useState<MachineDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<MachineDetail>(`/api/v1/machines/${params.id}`)
      .then(setMachine)
      .catch((err) => setError(err.message));
  }, [params.id]);

  if (error) return <p className="text-danger">{error}</p>;
  if (!machine) return <p className="text-muted">加载中</p>;

  return (
    <div>
      <h1 className="mb-6 text-xl font-semibold">{machine.name}</h1>
      <MachineForm machineId={machine.id} initial={machine} initialWindows={machine.windows} />
      <NodeConfigForm machineId={machine.id} />
    </div>
  );
}
