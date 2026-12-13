"use client";

import { useEffect, useMemo, useState } from "react";
import FullCalendar from "@fullcalendar/react";
import timeGridPlugin from "@fullcalendar/timegrid";
import dayGridPlugin from "@fullcalendar/daygrid";
import interactionPlugin from "@fullcalendar/interaction";
import zhCn from "@fullcalendar/core/locales/zh-cn";
import type { DateSelectArg, DatesSetArg, EventInput } from "@fullcalendar/core";
import type { DateClickArg } from "@fullcalendar/interaction";
import { api, ApiError } from "@/lib/api";
import { dayBookingStatus, windowsToBackgroundEvents } from "@/lib/availability";
import { btnPrimary, fieldClass } from "@/lib/cn";
import { fromDatetimeLocal, parseInstant, shanghaiParts, toDatetimeLocal } from "@/lib/format";
import type { MachineDetail } from "@/lib/types";

export function MachineCalendar({
  machine,
  canBook,
  currentUserId,
  onCreated,
}: {
  machine: MachineDetail;
  canBook: boolean;
  currentUserId: string;
  onCreated: () => void;
}) {
  const [viewRange, setViewRange] = useState(() => {
    const start = new Date();
    start.setDate(1);
    start.setHours(0, 0, 0, 0);
    const end = new Date(start);
    end.setMonth(end.getMonth() + 1);
    return { start, end };
  });
  const [startLocal, setStartLocal] = useState("");
  const [endLocal, setEndLocal] = useState("");
  const [note, setNote] = useState("");
  const [repeat, setRepeat] = useState<"none" | "daily" | "weekly">("none");
  const [until, setUntil] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const events = useMemo<EventInput[]>(() => {
    const background = windowsToBackgroundEvents(
      machine.windows,
      viewRange.start,
      viewRange.end,
    ).map((item, index) => ({
      id: `win-${index}`,
      start: item.start,
      end: item.end,
      display: "background" as const,
      backgroundColor: "var(--color-free)",
    }));
    const bookings = machine.bookings.map((booking) => {
      const queued = (booking.queue_ahead ?? 0) > 0;
      return {
        id: booking.id,
        title:
          booking.status === "pending"
            ? `待审批${queued ? ` · 排队${(booking.queue_ahead ?? 0) + 1}` : ""}${booking.renter_name ? ` · ${booking.renter_name}` : ""}`
            : `已占用${booking.renter_id === currentUserId ? " · 我" : ""}`,
        start: parseInstant(booking.start_at),
        end: parseInstant(booking.end_at),
        backgroundColor: booking.status === "pending" ? (queued ? "var(--color-queue)" : "var(--color-warn)") : "var(--color-accent)",
        borderColor: "transparent",
      };
    });
    return [...background, ...bookings];
  }, [machine.bookings, machine.windows, viewRange, currentUserId]);

  function applySelect(info: DateSelectArg) {
    if (info.allDay) {
      const p = shanghaiParts(info.start);
      const day = `${p.year}-${String(p.month).padStart(2, "0")}-${String(p.day).padStart(2, "0")}`;
      setStartLocal(`${day}T20:00`);
      setEndLocal(`${day}T22:00`);
    } else {
      setStartLocal(toDatetimeLocal(info.start));
      setEndLocal(toDatetimeLocal(info.end));
    }
    setMessage(null);
  }

  function onDateClick(info: DateClickArg) {
    if (info.view.type !== "dayGridMonth") return;
    const p = shanghaiParts(info.date);
    const day = `${p.year}-${String(p.month).padStart(2, "0")}-${String(p.day).padStart(2, "0")}`;
    setStartLocal(`${day}T20:00`);
    setEndLocal(`${day}T22:00`);
    setMessage(null);
  }

  function onDatesSet(arg: DatesSetArg) {
    setViewRange({ start: arg.start, end: arg.end });
  }

  useEffect(() => {
    if (!canBook || !startLocal || !endLocal) {
      setWarning(null);
      return;
    }
    const start_at = fromDatetimeLocal(startLocal);
    const end_at = fromDatetimeLocal(endLocal);
    api<{ ok: boolean; detail: string | null; queued: boolean; ahead: number }>(
      `/api/v1/machines/${machine.id}/check?start_at=${encodeURIComponent(start_at)}&end_at=${encodeURIComponent(end_at)}`,
    )
      .then((check) => {
        if (!check.ok) {
          setWarning(null);
          return;
        }
        setWarning(check.queued ? check.detail : null);
      })
      .catch(() => setWarning(null));
  }, [canBook, startLocal, endLocal, machine.id]);

  async function submit() {
    if (!startLocal || !endLocal) return;
    setChecking(true);
    setMessage(null);
    const start_at = fromDatetimeLocal(startLocal);
    const end_at = fromDatetimeLocal(endLocal);
    try {
      const check = await api<{ ok: boolean; detail: string | null; queued: boolean }>(
        `/api/v1/machines/${machine.id}/check?start_at=${encodeURIComponent(start_at)}&end_at=${encodeURIComponent(end_at)}`,
      );
      if (!check.ok) {
        setMessage(check.detail || "该时段不可预约");
        return;
      }
      const created = await api<{ bookings: unknown[]; queued: boolean; ahead: number }>("/api/v1/bookings", {
        method: "POST",
        body: JSON.stringify({
          machine_id: machine.id,
          start_at,
          end_at,
          note: note.trim() || null,
          repeat,
          until: until ? fromDatetimeLocal(`${until}T23:59`) : null,
        }),
      });
      setNote("");
      const count = created.bookings.length;
      let text = count > 1 ? `已提交 ${count} 条预约` : created.queued ? "已提交，进入排队" : "已提交，等待确认";
      if (created.queued) {
        text += `。该时段已有 ${created.ahead} 条待审申请，先到先得。`;
      }
      setMessage(text);
      setWarning(created.queued ? `该时段已有 ${created.ahead} 条待审申请。先到先得，仅当前序申请未通过时才会考虑本次申请。` : null);
      onCreated();
    } catch (err) {
      setMessage(err instanceof ApiError ? err.message : "提交失败");
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="border border-line bg-surface p-3">
        <div className="mb-3 flex flex-wrap gap-4 text-xs text-muted">
          <span className="flex items-center gap-1.5">
            <i className="inline-block h-3 w-3 bg-free" /> 可预约
          </span>
          <span className="flex items-center gap-1.5">
            <i className="inline-block h-3 w-3 bg-warn" /> 待审批
          </span>
          <span className="flex items-center gap-1.5">
            <i className="inline-block h-3 w-3 bg-queue" /> 排队
          </span>
          <span className="flex items-center gap-1.5">
            <i className="inline-block h-3 w-3 bg-accent" /> 已占用
          </span>
        </div>
        <FullCalendar
          plugins={[dayGridPlugin, timeGridPlugin, interactionPlugin]}
          initialView="timeGridWeek"
          locale={zhCn}
          timeZone="Asia/Shanghai"
          headerToolbar={{ left: "prev,next today", center: "title", right: "dayGridMonth,timeGridWeek" }}
          buttonText={{ month: "月", week: "周", today: "今天" }}
          slotMinTime="00:00:00"
          slotMaxTime="24:00:00"
          allDaySlot={false}
          selectable={canBook}
          selectMirror
          height="auto"
          events={events}
          select={applySelect}
          dateClick={onDateClick}
          datesSet={onDatesSet}
          nowIndicator
          dayCellClassNames={(arg) => {
            if (arg.view.type !== "dayGridMonth") return [];
            return [`day-${dayBookingStatus(arg.date, machine.windows, machine.bookings)}`];
          }}
        />
      </div>

      {canBook ? (
        <form
          className="border border-line bg-surface p-5"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <h2 className="font-medium">预约</h2>
          <p className="mt-1 text-xs text-muted">时间均为北京时间（UTC+8），与日历一致。</p>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <label className="block text-sm">
              开始
              <input
                required
                type="datetime-local"
                className={fieldClass}
                value={startLocal}
                onChange={(e) => setStartLocal(e.target.value)}
              />
            </label>
            <label className="block text-sm">
              结束
              <input
                required
                type="datetime-local"
                className={fieldClass}
                value={endLocal}
                onChange={(e) => setEndLocal(e.target.value)}
              />
            </label>
            <label className="block text-sm">
              重复
              <select className={fieldClass} value={repeat} onChange={(e) => setRepeat(e.target.value as typeof repeat)}>
                <option value="none">不重复</option>
                <option value="daily">每日</option>
                <option value="weekly">每周</option>
              </select>
            </label>
            {repeat !== "none" ? (
              <label className="block text-sm">
                重复至
                <input type="date" className={fieldClass} value={until} onChange={(e) => setUntil(e.target.value)} />
              </label>
            ) : null}
          </div>
          <label className="mt-4 block text-sm">
            备注
            <textarea rows={2} className={fieldClass} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          {warning ? (
            <div className="mt-4 border border-warn bg-warn-bg px-4 py-3 text-sm text-warn-ink">
              {warning}
            </div>
          ) : null}
          {message ? <p className="mt-3 text-sm">{message}</p> : null}
          <button disabled={checking} className={`${btnPrimary} mt-4`}>
            {checking ? "提交中" : "提交"}
          </button>
        </form>
      ) : null}
    </div>
  );
}
