"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { HomeCompute } from "@/components/home-compute";
import { HomeInstances } from "@/components/home-instances";
import { HomeMachines } from "@/components/home-machines";
import { HomeAnnouncements, HomeBookings, HomeTodo } from "@/components/home-side";
import { api } from "@/lib/api";
import { btnGhost, btnPrimary } from "@/lib/cn";
import type { Announcement, Booking, Instance, Machine, TodoSummary } from "@/lib/types";

export default function HomePage() {
  const [machines, setMachines] = useState<Machine[] | null>(null);
  const [machinesError, setMachinesError] = useState<string | null>(null);
  const [instances, setInstances] = useState<Instance[] | null>(null);
  const [instancesError, setInstancesError] = useState<string | null>(null);
  const [summary, setSummary] = useState<TodoSummary | null>(null);
  const [bookings, setBookings] = useState<Booking[] | null>(null);
  const [announcements, setAnnouncements] = useState<Announcement[] | null>(null);

  const loadLive = useCallback(() => {
    api<Machine[]>("/api/v1/machines")
      .then((ms) => {
        setMachines(ms);
        setMachinesError(null);
      })
      .catch((e: Error) => setMachinesError(e.message));
    api<Instance[]>("/api/v1/instances")
      .then((xs) => {
        setInstances(xs);
        setInstancesError(null);
      })
      .catch((e: Error) => setInstancesError(e.message));
  }, []);

  useEffect(() => {
    loadLive();
    const t = setInterval(loadLive, 30000);
    return () => clearInterval(t);
  }, [loadLive]);

  useEffect(() => {
    api<TodoSummary>("/api/v1/tickets/summary").then(setSummary).catch(() => setSummary(null));
    api<Booking[]>("/api/v1/bookings?as=renter").then(setBookings).catch(() => setBookings([]));
    api<Announcement[]>("/api/v1/announcements?limit=4").then(setAnnouncements).catch(() => setAnnouncements([]));
  }, []);

  return (
    <div className="space-y-8">
      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
        <Link href="/instances/new" className={btnPrimary}>
          开实例
        </Link>
        <a href="#machines" className={btnGhost}>
          预约机器
        </a>
        <Link href="/tickets/new" className={btnGhost}>
          提交工单
        </Link>
        <Link href="/me/machines/new" className={btnGhost}>
          上架机器
        </Link>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-8">
          <HomeCompute machines={machines} error={machinesError} />
          <HomeInstances rows={instances} error={instancesError} />
        </div>
        <div className="min-w-0 space-y-8">
          <HomeTodo summary={summary} />
          <HomeBookings rows={bookings} />
          <HomeAnnouncements rows={announcements} />
        </div>
      </div>

      <div id="machines" className="scroll-mt-20">
        <HomeMachines machines={machines} error={machines === null ? machinesError : null} />
      </div>
    </div>
  );
}
