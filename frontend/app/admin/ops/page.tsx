"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage, tdCls, tdWrapCls, thCls } from "@/components/admin-tabs";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";

type OpsLog = {
  id: string; created_at: string; kind: string; target: string | null; summary: string;
  detail: string | null; ok: boolean; dry_run: boolean;
};

const KINDS: [string, string][] = [
  ["", "全部"], ["ticket", "工单"], ["booking", "预约"], ["anomaly", "异常"], ["idle", "空闲关机"],
  ["plan", "编排"], ["run", "运行"], ["error", "出错"],
];
const KIND_LABEL = Object.fromEntries(KINDS.filter(([k]) => k));

function targetLink(t: string | null) {
  if (!t) return null;
  const [kind, id] = t.split(":");
  if (kind === "ticket") return <Link className="text-accent" href={`/tickets/${id}`}>工单</Link>;
  if (kind === "instance") return <Link className="text-accent" href={`/instances/${id}`}>实例</Link>;
  if (kind === "booking") return <Link className="text-accent" href="/admin/bookings">预约</Link>;
  return null;
}

function pretty(detail: string | null): string {
  if (!detail) return "";
  try {
    const v = JSON.parse(detail);
    if (typeof v === "object" && v && "body" in v && Object.keys(v).length === 1) return String(v.body);
    if (typeof v === "object" && v && "note" in v && Object.keys(v).length === 1) return String(v.note);
    return JSON.stringify(v, null, 1);
  } catch {
    return detail;
  }
}

export default function OpsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<OpsLog[]>([]);
  const [runs, setRuns] = useState<OpsLog[]>([]);
  const [plan, setPlan] = useState<OpsLog | null>(null);
  const [kind, setKind] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user?.is_admin) return;
    api<OpsLog[]>(`/api/v1/admin/ops/log?limit=300${kind ? `&kind=${kind}` : ""}`).then(setRows).catch((e) => setError(e.message));
  }, [user, kind]);
  useEffect(() => {
    if (!user?.is_admin) return;
    api<OpsLog[]>("/api/v1/admin/ops/log?kind=run&limit=1").then(setRuns).catch(() => setRuns([]));
    api<OpsLog[]>("/api/v1/admin/ops/log?kind=plan&limit=20")
      .then((xs) => setPlan(xs.find((x) => !x.dry_run) ?? null))
      .catch(() => setPlan(null));
  }, [user]);

  const last = runs[0];
  const stale = last ? Date.now() - new Date(last.created_at).getTime() > 2 * 3600_000 : true;

  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">运维助手</h1>
      <p className="-mt-3 text-sm text-muted">
        GLM-5.3-Flash 每 5 分钟看一遍：回复交给管理员的工单（做不了的转人工），审批管理员名下机器的预约，
        发现异常给管理员开工单，关掉长时间空闲却占着 GPU 的实例，每天写一次空闲时间编排。
        账号是「运维助手」，所有动作都记在下面。配置在平台主机的 /etc/surplus/ops-agent.toml，改完下一轮生效。
      </p>
      <p className={cn("text-sm", stale ? "text-danger" : "text-muted")}>
        {last
          ? `最近记录：${formatDateTime(last.created_at)} · ${last.summary}${stale ? "（超过 2 小时没有记录，助手可能没在运行）" : ""}`
          : "还没有运行记录：确认平台主机上有 /etc/surplus/ops-agent.key，并且 surplus-ops.timer 已启用。"}
      </p>
      {plan ? (
        <section className="border border-line bg-surface p-4 text-sm">
          <div className="mb-1 text-xs text-muted">{plan.summary} · {formatDateTime(plan.created_at)}</div>
          <div className="whitespace-pre-wrap">{plan.detail}</div>
        </section>
      ) : null}
      <div className="flex flex-wrap gap-1 text-sm">
        {KINDS.map(([k, label]) => (
          <button key={k} onClick={() => setKind(k)}
            className={cn("border px-2 py-0.5", kind === k ? "border-accent text-accent" : "border-line text-muted")}>
            {label}
          </button>
        ))}
      </div>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <div className="overflow-x-auto border border-line bg-surface">
        <table className="w-full min-w-[640px] text-sm">
          <thead>
            <tr><th className={thCls}>时间</th><th className={thCls}>类别</th><th className={thCls}>做了什么</th><th className={thCls}></th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-t border-line align-top">
                <td className={cn(tdCls, "whitespace-nowrap text-muted")}>{formatDateTime(r.created_at)}</td>
                <td className={cn(tdCls, "whitespace-nowrap")}>
                  {KIND_LABEL[r.kind] ?? r.kind}{r.dry_run ? "（演练）" : ""}
                </td>
                <td className={cn(tdWrapCls, r.ok ? "" : "text-danger")}>
                  <button className="text-left" onClick={() => setOpen(open === r.id ? null : r.id)}>{r.summary}</button>
                  {open === r.id && r.detail ? (
                    <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap bg-canvas p-2 text-xs">{pretty(r.detail)}</pre>
                  ) : null}
                </td>
                <td className={cn(tdCls, "whitespace-nowrap")}>{targetLink(r.target)}</td>
              </tr>
            ))}
            {rows.length === 0 ? <tr><td className={tdCls} colSpan={4}>没有记录</td></tr> : null}
          </tbody>
        </table>
      </div>
    </AdminPage>
  );
}
