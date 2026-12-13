"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { AdminPage } from "@/components/admin-tabs";
import { TicketList } from "@/components/ticket-list";
import { api } from "@/lib/api";
import type { Ticket } from "@/lib/types";

export default function AdminTicketsPage() {
  const { user } = useAuth();
  const [rows, setRows] = useState<Ticket[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (user?.is_admin) api<Ticket[]>("/api/v1/tickets?box=all").then(setRows).catch((e) => setError(e.message));
  }, [user]);
  const active = rows.filter((t) => t.status === "open" || t.status === "in_progress");
  const done = rows.filter((t) => !(t.status === "open" || t.status === "in_progress"));
  return (
    <AdminPage isAdmin={user?.is_admin}>
      <h1 className="text-xl font-semibold">全部工单（进行中 {active.length}）</h1>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      <TicketList rows={active} empty="没有进行中的工单" />
      <h2 className="font-medium">已结束</h2>
      <TicketList rows={done} empty="没有" />
    </AdminPage>
  );
}
