"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { BookingList } from "@/components/booking-list";
import { TicketList } from "@/components/ticket-list";
import { api } from "@/lib/api";
import { btnPrimary } from "@/lib/cn";
import type { Booking, Ticket } from "@/lib/types";

/** 待办: booking approvals for my machines and the tickets I may handle, plus my own tickets. */
export default function InboxPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Booking[]>([]);
  const [todo, setTodo] = useState<Ticket[]>([]);
  const [mine, setMine] = useState<Ticket[]>([]);
  const [handled, setHandled] = useState<Ticket[]>([]);
  const handler = !!(user?.is_admin || user?.is_handler);

  useEffect(() => {
    api<Booking[]>("/api/v1/bookings?as=host").then(setRows).catch(() => setRows([]));
    api<Ticket[]>("/api/v1/tickets?box=mine").then(setMine).catch(() => setMine([]));
    if (handler) {
      api<Ticket[]>("/api/v1/tickets?box=todo").then(setTodo).catch(() => setTodo([]));
      api<Ticket[]>("/api/v1/tickets?box=handled").then(setHandled).catch(() => setHandled([]));
    }
  }, [handler]);

  const pending = rows.filter((row) => row.status === "pending");
  const rest = rows.filter((row) => row.status !== "pending");

  return (
    <div className="space-y-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-xl font-semibold">待办</h1>
        <Link href="/tickets/new" className={btnPrimary}>提交工单</Link>
      </header>
      <p className="-mt-4 text-sm text-muted">
        遇到问题或要申请资源，提交工单：可以交给高级用户处理，也可以直接交给管理员。
        {handler ? " 你是" + (user?.is_admin ? "管理员" : "高级用户") + "，下面「待我处理」里有你能处理的工单。" : ""}
      </p>

      <section>
        <h2 className="mb-3 font-medium">待我处理</h2>
        <div className="space-y-4">
          {handler ? (
            <div>
              <h3 className="mb-2 text-sm text-muted">工单（{todo.length}）</h3>
              <TicketList rows={todo} empty="没有待处理的工单" />
            </div>
          ) : null}
          <div>
            <h3 className="mb-2 text-sm text-muted">预约审批（{pending.length}）</h3>
            <BookingList rows={pending} onChange={(next) => setRows([...next, ...rest])} perspective="host" empty="没有待审批的预约" />
          </div>
        </div>
      </section>

      <section>
        <h2 className="mb-3 font-medium">我提交的工单</h2>
        <TicketList rows={mine} empty="还没有提交过工单" showCreator={false} />
      </section>

      {handler && handled.length ? (
        <section>
          <h2 className="mb-3 font-medium">我处理过的工单</h2>
          <TicketList rows={handled} empty="" />
        </section>
      ) : null}

      <section>
        <h2 className="mb-3 font-medium">预约审批记录</h2>
        <BookingList rows={rest} onChange={(next) => setRows([...pending, ...next])} perspective="host" empty="还没有审批过预约" />
      </section>
    </div>
  );
}
