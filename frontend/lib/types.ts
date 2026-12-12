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
  price_cpu?: number | null;
  price_mem?: number | null;
  price_gpu?: number | null;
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

// ---- on-demand instances ---------------------------------------------------
// count > 1: whole cards. count 1: mem_mib 0 = whole card, else a slice of mem_mib MiB and
// sm_pct % of the SMs (0 = in proportion to memory). frac is filled in by the node.
export type GpuSpec = { count: number; mem_mib?: number; sm_pct?: number; share?: number; frac?: number };
export type InstanceSpec = { cpus: number; mem_gb: number; gpu: GpuSpec; disk_gb: number; image?: string };

export type GpuSlice = { uuid: string; index: number; mem_limit_mib: number | null; sm_limit_pct: number | null; frac?: number };
export type Allocation = { cpus: number[]; mems: number[]; mem_gb: number; gpus: GpuSlice[] };

export type Stat = { now: number; peak: number; p95: number; avg: number };
export type Usage = {
  window_s: number;
  samples: number;
  cpu_pct: Stat;
  mem_gb: Stat;
  gpu_mem_mib: Stat;
  gpu_sm_pct: Stat;
  rootfs_gb: number;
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
  hourly_rate: number;
  total_cost: number;
  last_started_at: string | null;
  created_at: string;
  connect_hosts: string[];
  usage: Usage | null;
  data_disk: { used_gb: number; size_gb: number } | null;
  visibility: Visibility;
  access: "owner" | "shared";
  owner_name: string | null;
  stop_at: string | null;
  balloon: {
    borrowed_threads: number;
    lent_threads: number;
    busy_threads: number;
    cpu_wait_pct?: number | null;
    mem_guaranteed_gb?: number;
    mem_limit_gb?: number;
    mem_borrowed_gb?: number;
    mem_used_gb?: number;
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

export type PriceBreakdown = { cpu: number; mem: number; gpu: number; gpu_cards?: number; total: number };

export type Suggestion = {
  field: "cpus" | "mem_gb" | "gpu";
  from: number | GpuSpec;
  to: number | GpuSpec;
  why: string;
  rate_after: number;
};

export type InstanceDetail = {
  instance: Instance;
  events: { ts: number; kind: string; detail: string }[];
  suggestions: Suggestion[];
  price: PriceBreakdown;
  price_no_gpu: PriceBreakdown;
  sharing: Sharing | null;
  card_mib?: number;
  gpu_limits?: GpuLimits | null;
  n_cards?: number;
};

export type NodeGpu = {
  index: number; uuid: string; name: string; memory_mib: number; numa_node: number;
  tenants: number; used_frac: number; whole_taken: boolean;
  free_mem_mib: number; free_sm_pct: number; whole_card_free: boolean;
};
export type GpuShare = { share: number; of: number; mem_mib: number; sm_pct: number; whole: boolean };
export type GpuLimits = { min_mem_mib: number; min_sm_pct: number; max_mem_mib: number; ctx_mib: number; max_tenants: number };
export type NodeInfo = {
  cpu_model: string;
  numa_nodes: Record<string, number>;
  capacity: {
    cpus_total: number; cpus_used: number; cpus_free_by_node: Record<string, number>;
    mem_total_gb: number; mem_used_gb: number;
  };
  gpus: NodeGpu[];
  gpu_shares: GpuShare[];
  gpu_limits?: GpuLimits;
  instances: { total: number; running: number };
};

export type OndemandInfo = {
  node: NodeInfo;
  prices: { cpu: number; mem: number; gpu: number };
  workloads: Record<string, string>;
  is_owner: boolean;
  balance: number;
};

export type Recommendation = {
  workload: string;
  label: string;
  spec: InstanceSpec;
  reasons: string[];
  warnings: string[];
  fits_now: boolean;
  blockers: string[];
  price: PriceBreakdown;
  runway_hours: number | null;
};

export type CreditTxn = {
  id: string; kind: "grant" | "charge" | "earn" | "adjust"; amount: number; balance_after: number;
  instance_id: string | null; detail: string | null; created_at: string;
};
export type CreditSummary = { balance: number; txns: CreditTxn[]; spend_rate: number; earn_rate: number; as_of: string };

export type NodeConfig = {
  on_demand: boolean; node_url: string | null; has_token: boolean; connect_hosts: string | null;
  price_cpu: number; price_mem: number; price_gpu: number;
};
