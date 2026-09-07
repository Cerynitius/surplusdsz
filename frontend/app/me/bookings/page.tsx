"use client";

import { useEffect, useState } from "react";
import { BookingList } from "@/components/booking-list";
import { api } from "@/lib/api";
import type { Booking } from "@/lib/types";

export default function MyBookingsPage() {
  const [rows, setRows] = useState<Booking[]>([]);

  useEffect(() => {
    api<Booking[]>("/api/v1/bookings?as=renter").then(setRows).catch(() => setRows([]));
  }, []);

  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">预约</h1>
      <BookingList rows={rows} onChange={setRows} perspective="renter" />
    </div>
  );
}
