export type MachineKind = "cpu" | "gpu" | "mixed";
export type BookingStatus = "pending" | "approved" | "rejected" | "cancelled" | "completed";

export type Contacts = {
  bio: string | null;
  contact_email: string | null;
  wechat: string | null;
  wechat_group_nick: string | null;
  contact_other: string | null;
};

export type User = Contacts & {
  id: string;
  email: string;
  display_name: string;
  is_admin: boolean;
  notify_by_email: boolean;
  created_at: string;
};

export type Person = Contacts & {
  id: string;
  display_name: string;
  created_at: string;
  machines: Machine[];
};

export type Owner = Contacts & {
  id: string;
  display_name: string;
};

export type Machine = {
  id: string;
  owner_id: string;
  owner?: Owner | null;
  name: string;
  kind: MachineKind;
  cpu_model: string;
  cpu_cores: number;
  memory_gb: number;
  gpu_model: string | null;
  gpu_count: number | null;
  location: string | null;
  timezone: string;
  auto_approve: boolean;
  is_active: boolean;
  disk: string | null;
  os_name: string | null;
  notes: string | null;
  how_to_connect: string | null;
  cuda_version: string | null;
  is_vps: boolean;
  has_python: boolean;
  has_conda: boolean;
  has_cuda: boolean;
  created_at: string;
  next_gap: string | null;
};

export type AvailabilityWindow = {
  id?: string;
  weekday: number;
  start_time: string;
  end_time: string;
  timezone?: string;
  repeat?: "weekly" | "daily";
};

export type CalendarBooking = {
  id: string;
  start_at: string;
  end_at: string;
  status: string;
  renter_id: string;
  renter_name: string | null;
  note: string | null;
  created_at?: string | null;
  queue_ahead?: number;
};

export type MachineDetail = Machine & {
  windows: AvailabilityWindow[];
  bookings: CalendarBooking[];
};

export type Booking = {
  id: string;
  machine_id: string;
  machine_name: string | null;
  machine_kind: string | null;
  renter_id: string;
  renter_name: string | null;
  start_at: string;
  end_at: string;
  status: BookingStatus;
  note: string | null;
  decided_by: string | null;
  decided_at: string | null;
  created_at: string;
  auto_approved: boolean;
  series_id?: string | null;
  queue_ahead?: number;
};

export type Announcement = {
  id: string;
  title: string;
  body: string;
  pinned: boolean;
  author_id: string;
  created_at: string;
};

export type Invite = {
  id: string;
  code: string;
  created_by: string;
  used_by: string | null;
  expires_at: string | null;
  created_at: string;
};

export const KIND_LABEL: Record<MachineKind, string> = {
  cpu: "纯 CPU",
  gpu: "纯 GPU",
  mixed: "混合",
};

export const WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];

export const STATUS_LABEL: Record<BookingStatus, string> = {
  pending: "待审批",
  approved: "已批准",
  rejected: "已拒绝",
  cancelled: "已取消",
  completed: "已结束",
};

export function specLine(machine: Pick<Machine, "cpu_cores" | "memory_gb" | "gpu_model" | "gpu_count">) {
  const parts = [`${machine.cpu_cores} 核`, `${machine.memory_gb}G`];
  if (machine.gpu_model) {
    parts.push(machine.gpu_count && machine.gpu_count > 1 ? `${machine.gpu_model}×${machine.gpu_count}` : machine.gpu_model);
  }
  return parts.join(" · ");
}

export function envLine(
  machine: Pick<Machine, "is_vps" | "has_python" | "has_conda" | "has_cuda" | "cuda_version">,
) {
  const parts: string[] = [machine.is_vps ? "VPS" : "物理机"];
  if (machine.has_python) parts.push("Python");
  if (machine.has_conda) parts.push("Conda");
  if (machine.has_cuda) parts.push(machine.cuda_version ? `CUDA ${machine.cuda_version}` : "CUDA");
  else if (machine.cuda_version) parts.push(`CUDA ${machine.cuda_version}`);
  return parts.join(" · ");
}

export function hasContacts(person: Contacts | null | undefined) {
  if (!person) return false;
  return Boolean(person.contact_email || person.wechat || person.wechat_group_nick || person.contact_other);
}
