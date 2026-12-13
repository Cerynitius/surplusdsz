"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { btnGhost, btnPrimary, cn, fieldClass } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { TICKET_CATEGORY_LABEL, TICKET_SCOPE_LABEL, TICKET_STATUS_LABEL, type TicketDetail } from "@/lib/types";

const EVENT_TEXT: Record<string, string> = {
  created: "提交了工单", comment: "回复", claimed: "认领了", released: "放回了待认领", resolved: "标记为已解决",
  closed: "关闭了工单", reopened: "重新打开了", escalated: "转给了管理员",
};

export default function TicketPage() {
  const params = useParams<{ id: string }>();
  const [t, setT] = useState<TicketDetail | null>(null);
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<TicketDetail>(`/api/v1/tickets/${params.id}`).then(setT).catch((e) => setError(e.message));
  }, [params.id]);
  useEffect(load, [load]);

  async function act(path: string, needNote = false, ask?: string) {
    if (needNote && !note.trim()) return setError("请先在下面的框里写明原因");
    if (ask && !confirm(ask)) return;
    setBusy(true);
    setError(null);
    try {
      const next = await api<TicketDetail>(`/api/v1/tickets/${params.id}/${path}`, {
        method: "POST", body: JSON.stringify({ body: note.trim() || null }),
      });
      setNote("");
      if (path === "escalate" && !next.is_creator && !next.can_handle) { window.location.href = "/me/inbox"; return; }
      setT(next);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  if (!t) return error ? <p className="text-danger">{error}</p> : <p className="text-muted">加载中</p>;
  const active = t.status === "open" || t.status === "in_progress";

  return (
    <div className="max-w-3xl space-y-6">
      <p className="text-sm text-muted"><Link href="/me/inbox" className="text-accent">待办</Link> · 工单</p>
      <section className="border border-line bg-surface p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h1 className="min-w-0 text-xl font-semibold break-words">{t.title}</h1>
          <span className={cn("px-1.5 text-xs leading-5",
            t.status === "open" ? "bg-warn text-white" : t.status === "in_progress" ? "bg-accent text-white" : "border border-line text-muted")}>
            {TICKET_STATUS_LABEL[t.status]}
          </span>
        </div>
        <p className="mt-2 text-xs text-muted">
          {TICKET_CATEGORY_LABEL[t.category]} · {t.creator.display_name} 提交于 {formatDateTime(t.created_at)} · 交给{TICKET_SCOPE_LABEL[t.scope]}
          {t.assignee ? ` · ${t.assignee.display_name} 处理` : " · 还没人认领"}
          {t.instance_id ? <> · 实例 <Link href={`/instances/${t.instance_id}`} className="text-accent">{t.instance_name ?? "已释放"}</Link></> : null}
          {t.machine_id ? <> · 机器 <Link href={`/machines/${t.machine_id}`} className="text-accent">{t.machine_name}</Link></> : null}
        </p>
        <p className="mt-4 whitespace-pre-wrap text-sm">{t.body}</p>
      </section>

      <section>
        <h2 className="mb-3 font-medium">记录</h2>
        <ol className="space-y-3">
          {t.events.filter((e) => e.kind !== "created").map((e, i) => (
            <li key={i} className={e.kind === "comment" ? "border border-line bg-surface p-4 text-sm" : "px-1 text-xs text-muted"}>
              <div className={e.kind === "comment" ? "mb-1 text-xs text-muted" : ""}>
                {e.author.display_name} {EVENT_TEXT[e.kind] ?? e.kind} · {formatDateTime(e.created_at)}
                {e.kind !== "comment" && e.body ? `：${e.body}` : ""}
              </div>
              {e.kind === "comment" ? <div className="whitespace-pre-wrap">{e.body}</div> : null}
            </li>
          ))}
          {t.events.length <= 1 ? <li className="text-sm text-muted">还没有回复</li> : null}
        </ol>
      </section>

      <section className="space-y-3 border border-line bg-surface p-5">
        <textarea className={fieldClass} rows={4} value={note} onChange={(e) => setNote(e.target.value)}
          placeholder={t.can_handle ? "回复，或写处理说明 / 驳回原因" : "补充说明"} />
        {error ? <p className="text-sm text-danger">{error}</p> : null}
        <div className="flex flex-wrap gap-2">
          <button className={btnPrimary} disabled={busy || !note.trim()} onClick={() => act("comments")}>回复</button>
          {t.can_handle && active ? (
            <>
              {t.status === "open" || !t.assignee ? <button className={btnGhost} disabled={busy} onClick={() => act("claim")}>认领</button> : null}
              <button className={btnGhost} disabled={busy} onClick={() => act("resolve")}>标记已解决</button>
              <button className={btnGhost} disabled={busy} onClick={() => act("close", true, "驳回后工单关闭，提交人可以重新打开。确定驳回？")}>驳回</button>
              {t.scope === "handlers" ? (
                <button className={btnGhost} disabled={busy} onClick={() => act("escalate", false, "转给管理员后，高级用户就看不到这张工单了。确定？")}>转给管理员</button>
              ) : null}
              {t.assignee && t.status === "in_progress" ? <button className={btnGhost} disabled={busy} onClick={() => act("release")}>放回待认领</button> : null}
            </>
          ) : null}
          {t.is_creator && active ? (
            <>
              {t.scope === "handlers" && !t.can_handle ? <button className={btnGhost} disabled={busy} onClick={() => act("escalate", false, "直接转给管理员处理？")}>改交管理员</button> : null}
              <button className={btnGhost} disabled={busy} onClick={() => act("close", false, "撤销这张工单？")}>撤销</button>
            </>
          ) : null}
          {t.is_creator && !active ? <button className={btnGhost} disabled={busy} onClick={() => act("reopen")}>重新打开</button> : null}
        </div>
      </section>
    </div>
  );
}
