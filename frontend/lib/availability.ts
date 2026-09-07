import type { AvailabilityWindow } from "@/lib/types";
import { nextCivilDay, parseInstant, shanghaiInstant, shanghaiParts, weekdayMon0 } from "@/lib/format";

function parseHm(value: string) {
  const [h, m] = value.split(":").map(Number);
  return h * 60 + m;
}

function ymd(value: Date) {
  const p = shanghaiParts(value);
  return { year: p.year, month: p.month, day: p.day };
}

function ymdKey(value: { year: number; month: number; day: number }) {
  return value.year * 10000 + value.month * 100 + value.day;
}

function appliesToWeekday(window: AvailabilityWindow, weekday: number) {
  return window.repeat === "daily" || window.weekday >= 7 || window.weekday === weekday;
}

export function windowsToBackgroundEvents(
  windows: AvailabilityWindow[],
  rangeStart: Date,
  rangeEnd: Date,
) {
  const events: Array<{ start: Date; end: Date; display: "background" }> = [];
  let cursor = ymd(rangeStart);
  const limit = ymd(rangeEnd);
  while (ymdKey(cursor) < ymdKey(limit)) {
    const weekday = weekdayMon0(cursor.year, cursor.month, cursor.day);
    for (const window of windows) {
      if (!appliesToWeekday(window, weekday)) continue;
      const startMin = parseHm(window.start_time);
      const endMin = parseHm(window.end_time);
      const start = shanghaiInstant(
        cursor.year,
        cursor.month,
        cursor.day,
        Math.floor(startMin / 60),
        startMin % 60,
      );
      if (window.start_time === window.end_time) {
        const nxt = nextCivilDay(cursor.year, cursor.month, cursor.day);
        events.push({
          start,
          end: shanghaiInstant(nxt.year, nxt.month, nxt.day),
          display: "background",
        });
      } else if (endMin > startMin) {
        events.push({
          start,
          end: shanghaiInstant(
            cursor.year,
            cursor.month,
            cursor.day,
            Math.floor(endMin / 60),
            endMin % 60,
          ),
          display: "background",
        });
      } else {
        const nxt = nextCivilDay(cursor.year, cursor.month, cursor.day);
        events.push({
          start,
          end: shanghaiInstant(nxt.year, nxt.month, nxt.day, Math.floor(endMin / 60), endMin % 60),
          display: "background",
        });
      }
    }
    cursor = nextCivilDay(cursor.year, cursor.month, cursor.day);
    if (events.length > 800) break;
  }
  return events;
}

function overlapsDay(start: string, end: string, day: { year: number; month: number; day: number }) {
  const from = shanghaiInstant(day.year, day.month, day.day);
  const nxt = nextCivilDay(day.year, day.month, day.day);
  const to = shanghaiInstant(nxt.year, nxt.month, nxt.day);
  return parseInstant(start) < to && parseInstant(end) > from;
}

export function dayBookingStatus(
  day: Date,
  windows: AvailabilityWindow[],
  bookings: Array<{ start_at: string; end_at: string; status: string }>,
): "none" | "free" | "pending" | "busy" | "mixed" {
  const from = ymd(day);
  const next = nextCivilDay(from.year, from.month, from.day);
  const available =
    windowsToBackgroundEvents(
      windows,
      shanghaiInstant(from.year, from.month, from.day),
      shanghaiInstant(next.year, next.month, next.day),
    ).length > 0;
  const pending = bookings.some((row) => row.status === "pending" && overlapsDay(row.start_at, row.end_at, from));
  const busy = bookings.some((row) => row.status === "approved" && overlapsDay(row.start_at, row.end_at, from));
  if (busy && pending) return "mixed";
  if (busy) return "busy";
  if (pending) return "pending";
  if (available) return "free";
  return "none";
}
