"use client";

import { useEffect, useState } from "react";
import { BookingList } from "@/components/booking-list";
import { api } from "@/lib/api";
import type { Booking } from "@/lib/types";

export default function InboxPage() {
  const [rows, setRows] = useState<Booking[]>([]);

  useEffect(() => {
    api<Booking[]>("/api/v1/bookings?as=host").then(setRows).catch(() => setRows([]));
  }, []);

  const pending = rows.filter((row) => row.status === "pending");
  const rest = rows.filter((row) => row.status !== "pending");

  return (
    <div className="space-y-8">
      <h1 className="text-xl font-semibold">审批</h1>
      <section>
        <h2 className="mb-3 text-sm text-muted">待处理</h2>
        <BookingList rows={pending} onChange={(next) => setRows([...next, ...rest])} perspective="host" />
      </section>
      <section>
        <h2 className="mb-3 text-sm text-muted">记录</h2>
        <BookingList rows={rest} onChange={(next) => setRows([...pending, ...next])} perspective="host" />
      </section>
    </div>
  );
}
