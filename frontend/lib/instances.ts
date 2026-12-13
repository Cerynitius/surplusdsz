import type { GpuLimits, GpuSpec, Instance, InstanceSpec } from "@/lib/types";

export const DEFAULT_CARD_MIB = 16384;
export const DEFAULT_GPU_LIMITS: GpuLimits = { min_mem_mib: 1024, min_sm_pct: 10, max_mem_mib: 16000, ctx_mib: 384, max_tenants: 8 };

/** Slice memory in MiB, or null for whole cards / no GPU. Understands the older n/4 form. */
export function sliceMib(g: GpuSpec | undefined | null, cardMib = DEFAULT_CARD_MIB, ctx = 384): number | null {
  if (!g || g.count !== 1) return null;
  if (g.mem_mib) return g.mem_mib;
  if (g.share && g.share < 4) return Math.floor(((cardMib - 4 * ctx) * g.share) / 4);
  return null;
}

/** SM % a slice gets: the given one, or in proportion to its memory (same rule as the node). */
export function sliceSm(g: GpuSpec, cardMib = DEFAULT_CARD_MIB, ctx = 384): number {
  const mem = sliceMib(g, cardMib, ctx) ?? 0;
  if (g.sm_pct) return g.sm_pct;
  return Math.max(10, Math.min(100, Math.round((100 * (mem + ctx)) / cardMib)));
}

/** Cards' worth a GPU request takes (the larger of its memory and compute share). */
export function gpuFrac(g: GpuSpec | undefined | null, cardMib = DEFAULT_CARD_MIB, ctx = 384): number {
  if (!g || g.count <= 0) return 0;
  if (g.count > 1) return g.count;
  const mem = sliceMib(g, cardMib, ctx);
  if (mem === null) return 1;
  return Math.min(1, Math.max((mem + ctx) / cardMib, sliceSm(g, cardMib, ctx) / 100));
}

export function gpuLabel(g: GpuSpec | undefined | null, cardMib = DEFAULT_CARD_MIB): string {
  if (!g || g.count <= 0) return "无 GPU";
  if (g.count > 1) return `${g.count} 张整卡`;
  const mem = sliceMib(g, cardMib);
  if (mem === null) return "1 张整卡";
  return `${(mem / 1024).toFixed(2)} GB 显存 + ${sliceSm(g, cardMib)}% 算力`;
}

export function specLine(spec: InstanceSpec, cardMib = DEFAULT_CARD_MIB): string {
  return `${cpuLabel(spec.cpus)} · ${spec.mem_gb} GB 内存 · ${gpuLabel(spec.gpu, cardMib)} · 数据盘 ${spec.disk_gb} GB`;
}

/** Below one CPU an instance gets a time share (quota) of a shared core. */
export function cpuLabel(cpus: number | string): string {
  const c = Number(cpus);
  return c < 1 ? `${c} 个 CPU（共享核）` : `${c} 线程`;
}

// CPU 0.25/0.5/0.75 or whole threads; memory in 0.25 GB steps from 0.5 GB (node allocator.check_spec)
export const CPU_MIN = 0.25;
export const MEM_MIN = 0.5;
export const MEM_STEP = 0.25;

export const STATUS_LABEL: Record<Instance["status"], string> = {
  running: "运行中",
  stopped: "已关机",
  error: "异常",
};

export function sshCommands(inst: Instance): string[] {
  if (!inst.ports) return [];
  const hosts = inst.connect_hosts.length ? inst.connect_hosts : ["<机器地址>"];
  return hosts.map((h) => `ssh -p ${inst.ports!.ssh} root@${h}`);
}

export function jupyterUrls(inst: Instance): string[] {
  if (!inst.ports) return [];
  const hosts = inst.connect_hosts.length ? inst.connect_hosts : ["<机器地址>"];
  // Jupyter is served over TLS (self-signed, per instance): its token is the root password
  return hosts.map((h) => `https://${h}:${inst.ports!.jupyter}/lab?token=${encodeURIComponent(inst.password ?? "")}`);
}

export function mib(v: number): string {
  return v >= 1024 ? `${(v / 1024).toFixed(1)} GB` : `${Math.round(v)} MB`;
}
