"use client";

import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { btnPrimary, fieldClass } from "@/lib/cn";
import { TICKET_CATEGORY_LABEL, type Instance, type TicketCategory, type TicketDetail, type TicketScope } from "@/lib/types";

function NewTicket() {
  const router = useRouter();
  const search = useSearchParams();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [category, setCategory] = useState<TicketCategory>(search.get("instance") ? "instance" : "other");
  const [scope, setScope] = useState<TicketScope>("handlers");
  const [instanceId, setInstanceId] = useState(search.get("instance") ?? "");
  const [insts, setInsts] = useState<Instance[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    api<Instance[]>("/api/v1/instances").then((xs) => setInsts(xs.filter((i) => i.access === "owner"))).catch(() => setInsts([]));
  }, []);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      const t = await api<TicketDetail>("/api/v1/tickets", {
        method: "POST",
        body: JSON.stringify({ title, body, category, scope, instance_id: instanceId || null }),
      });
      router.push(`/tickets/${t.id}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "提交失败");
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="max-w-2xl space-y-5">
      <h1 className="text-xl font-semibold">提交工单</h1>
      <fieldset className="space-y-2 text-sm">
        <legend className="mb-1">交给谁处理</legend>
        <label className="flex items-start gap-2">
          <input type="radio" className="mt-1" checked={scope === "handlers"} onChange={() => setScope("handlers")} />
          <span>高级用户<span className="ml-2 text-muted">管理员授权的熟手，一般问题更快有人接；处理不了会转给管理员</span></span>
        </label>
        <label className="flex items-start gap-2">
          <input type="radio" className="mt-1" checked={scope === "admins"} onChange={() => setScope("admins")} />
          <span>管理员<span className="ml-2 text-muted">只有管理员能看到，适合账号、权限、机器本身的问题</span></span>
        </label>
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="text-sm">
          类型
          <select className={fieldClass} value={category} onChange={(e) => setCategory(e.target.value as TicketCategory)}>
            {Object.entries(TICKET_CATEGORY_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="text-sm">
          相关实例（可选）
          <select className={fieldClass} value={instanceId} onChange={(e) => setInstanceId(e.target.value)}>
            <option value="">不关联</option>
            {insts.map((i) => <option key={i.id} value={i.id}>{i.name} · {i.machine_name}</option>)}
          </select>
        </label>
      </div>
      <label className="block text-sm">
        标题
        <input className={fieldClass} value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} required placeholder="一句话说清楚，例如：实例 SSH 连不上" />
      </label>
      <label className="block text-sm">
        详细说明
        <textarea className={fieldClass} rows={8} value={body} onChange={(e) => setBody(e.target.value)} required
          placeholder="发生了什么、什么时候开始、试过什么、报错原文" />
      </label>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <button className={btnPrimary} disabled={pending}>{pending ? "提交中" : "提交"}</button>
    </form>
  );
}

export default function NewTicketPage() {
  return (
    <Suspense fallback={<p className="text-muted">加载中</p>}>
      <NewTicket />
    </Suspense>
  );
}
