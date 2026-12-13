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
  is_handler?: boolean;
  notify_by_email: boolean;
  ssh_pubkeys: string | null;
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
  bookable?: boolean;
  admin_disabled?: boolean;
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
  on_demand?: boolean;
  node_down_since?: string | null;
  node_error?: string | null;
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
  decision_note?: string | null;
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

// ---- on-demand instances ---------------------------------------------------
// count > 1: whole cards. count 1: mem_mib 0 = whole card, else a slice of mem_mib MiB and
// sm_pct % of the SMs (0 = in proportion to memory). frac is filled in by the node.
export type GpuSpec = { count: number; mem_mib?: number; sm_pct?: number; share?: number; frac?: number };
export type InstanceSpec = { cpus: number; mem_gb: number; gpu: GpuSpec; disk_gb: number; image?: string };

export type GpuSlice = { uuid: string; index: number; mem_limit_mib: number | null; sm_limit_pct: number | null; frac?: number };
export type Allocation = {
  cpus: number[]; mems: number[]; mem_gb: number; gpus: GpuSlice[];
  cpu_quota?: number | null; // fractional CPU: share of the (shared) thread in cpus
  hold?: number[];
};

export type Stat = { now: number; peak: number; p95: number; avg: number };
export type Usage = {
  window_s: number;
  samples: number;
  cpu_pct: Stat;
  mem_gb: Stat;
  gpu_mem_mib: Stat;
  gpu_sm_pct: Stat;
  rootfs_gb: number;
  rootfs_limit_gb?: number | null;
};

export type Instance = {
  id: string;
  machine_id: string;
  machine_name: string | null;
  user_id: string;
  name: string;
  spec: InstanceSpec;
  workload: string | null;
  status: "running" | "stopped" | "error";
  gpu_mode: "normal" | "none";
  alloc: Allocation | null;
  ports: { ssh: number; jupyter: number; app: number } | null;
  password: string | null;
  note: string | null;
  idle_stop_hours: number;
  last_started_at: string | null;
  created_at: string;
  connect_hosts: string[];
  usage: Usage | null;
  data_disk: { used_gb: number; size_gb: number } | null;
  visibility: Visibility;
  access: "owner" | "shared";
  owner_name: string | null;
  stop_at: string | null;
  jupyter?: boolean | null;
  node_down_since?: string | null;
  node_error?: string | null;
  balloon: {
    borrowed_threads: number;
    lent_threads: number;
    busy_threads: number;
    cpu_wait_pct?: number | null;
    mem_guaranteed_gb?: number;
    mem_limit_gb?: number;
    mem_borrowed_gb?: number;
    mem_used_gb?: number;
    cpu_loaned_out?: number;
    cpu_on_loan?: number;
    cpu_squeezed?: boolean;
    cpu_squeezed_cap?: number | null;
    mem_idle?: boolean; // elastic shrink: idle, part of the unused guarantee may be lent
    mem_idle_lendable_gb?: number;
  } | null;
};

export type BaseImage = { tag: string; size_gb: number; created: string | null; title: string | null; default: boolean };
export type UserImage = {
  id: string;
  machine_id: string;
  machine_name: string | null;
  name: string;
  note: string | null;
  tag: string;
  base_image: string | null;
  source_instance_id: string | null;
  source_name: string | null;
  status: "saving" | "ready" | "failed";
  size_gb: number | null;
  error: string | null;
  created_at: string;
};
export type MachineImages = { default: string | null; base: BaseImage[]; mine: UserImage[] };
export type SeriesPoint = { ts: number; cpu_pct: number; mem_gb: number; gpu_mem_mib: number; gpu_sm_pct: number };
export type Series = {
  window_s: number;
  interval_s: number;
  points: SeriesPoint[];
  limits: { cpus: number | null; mem_gb: number | null; gpu_mem_mib: number | null };
};

export type Visibility = "private" | "users" | "members";
export type Sharing = { visibility: Visibility; users: { id: string; email: string; display_name: string }[] };

export type Suggestion = {
  field: "cpus" | "mem_gb" | "gpu";
  from: number | GpuSpec;
  to: number | GpuSpec;
  why: string;
};

export type InstanceDetail = {
  instance: Instance;
  events: { ts: number; kind: string; detail: string }[];
  suggestions: Suggestion[];
  sharing: Sharing | null;
  card_mib?: number;
  gpu_limits?: GpuLimits | null;
  n_cards?: number;
};

export type NodeGpu = {
  index: number; uuid: string; name: string; memory_mib: number; numa_node: number;
  tenants: number; used_frac: number; whole_taken: boolean;
  free_mem_mib: number; free_sm_pct: number; whole_card_free: boolean;
  external_mib: number; util_pct: number | null;
};
export type GpuShare = { share: number; of: number; mem_mib: number; sm_pct: number; whole: boolean };
export type GpuLimits = { min_mem_mib: number; min_sm_pct: number; max_mem_mib: number; ctx_mib: number; max_tenants: number };
export type NodeInfo = {
  cpu_model: string;
  numa_nodes: Record<string, number>;
  capacity: {
    cpus_total: number; cpus_used: number; cpus_free_by_node: Record<string, number>;
    cpus_idle_lendable?: number; // whole cores of long-idle instances a new instance may take
    mem_total_gb: number; mem_used_gb: number;
  };
  gpus: NodeGpu[];
  gpu_shares: GpuShare[];
  gpu_limits?: GpuLimits;
  instances: { total: number; running: number };
};

export type OndemandInfo = {
  node: NodeInfo;
  workloads: Record<string, string>;
  is_owner: boolean;
};

export type Recommendation = {
  workload: string;
  label: string;
  spec: InstanceSpec;
  reasons: string[];
  warnings: string[];
  fits_now: boolean;
  blockers: string[];
};

export type NodeConfig = {
  on_demand: boolean; node_url: string | null; has_token: boolean; connect_hosts: string | null;
};

export type TicketStatus = "open" | "in_progress" | "resolved" | "closed";
export type TicketScope = "handlers" | "admins";
export type TicketCategory = "instance" | "machine" | "account" | "request" | "other";
export type PersonRef = { id: string; display_name: string };
export type Ticket = {
  id: string; title: string; body: string; category: TicketCategory; scope: TicketScope; status: TicketStatus;
  creator: PersonRef; assignee: PersonRef | null;
  instance_id: string | null; instance_name: string | null; machine_id: string | null; machine_name: string | null;
  created_at: string; updated_at: string; closed_at: string | null;
  is_creator: boolean; can_handle: boolean;
};
export type TicketEvent = { kind: string; body: string | null; author: PersonRef; created_at: string };
export type TicketDetail = Ticket & { events: TicketEvent[] };
export type TodoSummary = { todo_tickets: number; pending_bookings: number; mine_active: number };

export const TICKET_STATUS_LABEL: Record<TicketStatus, string> = {
  open: "待认领", in_progress: "处理中", resolved: "已解决", closed: "已关闭",
};
export const TICKET_SCOPE_LABEL: Record<TicketScope, string> = { handlers: "高级用户", admins: "管理员" };
export const TICKET_CATEGORY_LABEL: Record<TicketCategory, string> = {
  instance: "实例问题", machine: "机器问题", account: "账号", request: "资源申请", other: "其他",
};
