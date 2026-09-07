export const TZ = "Asia/Shanghai";
export const TZ_OFFSET = "+08:00";

function pad(n: number) {
  return String(n).padStart(2, "0");
}

export function shanghaiParts(value: Date) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(value);
  const get = (type: string) => parts.find((part) => part.type === type)?.value ?? "00";
  return {
    year: Number(get("year")),
    month: Number(get("month")),
    day: Number(get("day")),
    hour: Number(get("hour")),
    minute: Number(get("minute")),
  };
}

/** Wall-clock YYYY-MM-DDTHH:mm in UTC+8, for datetime-local inputs. */
export function toDatetimeLocal(value: Date) {
  const p = shanghaiParts(value);
  return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/** Interpret datetime-local / date+time as UTC+8 and return an offset ISO string. */
export function fromDatetimeLocal(value: string) {
  const trimmed = value.trim();
  if (!trimmed) return trimmed;
  if (/Z$|[+-]\d{2}:\d{2}$/.test(trimmed)) return trimmed;
  const withSeconds = trimmed.length === 16 ? `${trimmed}:00` : trimmed;
  return `${withSeconds}${TZ_OFFSET}`;
}

export function shanghaiInstant(year: number, month: number, day: number, hour = 0, minute = 0) {
  return new Date(
    `${year}-${pad(month)}-${pad(day)}T${pad(hour)}:${pad(minute)}:00${TZ_OFFSET}`,
  );
}

export function parseInstant(value: string) {
  if (/Z$|[+-]\d{2}:\d{2}$/.test(value)) return new Date(value);
  return new Date(`${value}Z`);
}

export function nextCivilDay(year: number, month: number, day: number) {
  const utc = new Date(Date.UTC(year, month - 1, day + 1));
  return { year: utc.getUTCFullYear(), month: utc.getUTCMonth() + 1, day: utc.getUTCDate() };
}

export function weekdayMon0(year: number, month: number, day: number) {
  return (new Date(Date.UTC(year, month - 1, day)).getUTCDay() + 6) % 7;
}

export function formatDateTime(value: string | Date) {
  const date = typeof value === "string" ? parseInstant(value) : value;
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: TZ,
    month: "numeric",
    day: "numeric",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatRange(start: string, end: string) {
  return `${formatDateTime(start)} – ${formatDateTime(end)}`;
}
