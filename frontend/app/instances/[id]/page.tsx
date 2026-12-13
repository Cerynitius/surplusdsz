"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { api } from "@/lib/api";
import { btnGhost, btnPrimary, cn, fieldClass } from "@/lib/cn";
import { CPU_MIN, DEFAULT_CARD_MIB, MEM_MIN, MEM_STEP, STATUS_LABEL, cpuLabel, gpuLabel, jupyterUrls, mib, specLine, sshCommands } from "@/lib/instances";
import { GpuPicker } from "@/components/gpu-picker";
import { SharingForm } from "@/components/sharing-form";
import { SaveImage, StopAtControl } from "@/components/instance-tools";
import { UsageCharts } from "@/components/usage-charts";
import { InstanceFiles } from "@/components/instance-files";
import { formatDateTime } from "@/lib/format";
import type { GpuSpec, InstanceDetail, InstanceSpec, Stat } from "@/lib/types";

function Copy({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      className="ml-2 text-xs text-accent"
      onClick={() => {
        navigator.clipboard.writeText(text);
        setDone(true);
        setTimeout(() => setDone(false), 1200);
      }}
    >
      {done ? "已复制" : "复制"}
    </button>
  );
}

function Meter({ label, stat, total, fmt }: { label: string; stat: Stat; total: number; fmt: (v: number) => string }) {
  const pct = total > 0 ? Math.min(100, (stat.now / total) * 100) : 0;
  const peak = total > 0 ? Math.min(100, (stat.peak / total) * 100) : 0;
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span>{label}</span>
        <span className="text-muted">
          {fmt(stat.now)} / {fmt(total)} · 峰值 {fmt(stat.peak)}
        </span>
      </div>
      <div className="relative mt-1 h-2 bg-canvas">
        <div className="absolute inset-y-0 left-0 bg-accent" style={{ width: `${pct}%` }} />
        <div className="absolute inset-y-0 w-0.5 bg-ink" style={{ left: `${peak}%` }} title="峰值" />
      </div>
    </div>
  );
}

const EVENT_LABEL: Record<string, string> = {
  created: "创建", started: "开机", stopped: "关机", force_stopped: "被强制关机", exited: "容器退出",
  resized: "改配置", start_failed: "开机失败", deleted: "释放", mount_failed: "数据盘挂载失败",
  image_saving: "开始保存镜像", image_saved: "镜像保存好了", image_failed: "镜像保存失败",
  guard_stopped: "内存不足被自动关机", guard_stopped_orphan: "内存不足被自动关机", guard_revoked_loan: "内存不足，收回借用的内存",
  balloon_cpu: "核调度气球", balloon_mem: "内存气球", membal_revoked: "收回借用的内存", mem_idle: "空闲降配", mem_wake: "恢复全额",
  cpu_moved: "换到空闲核", cpu_squeezed: "让出借来的核", cpu_unsqueezed: "恢复优先级", cpu_move_failed: "换核失败", membal_made_room: "腾出内存",
  balloon_apply_failed: "核调度设置失败", membal_apply_failed: "内存气球设置失败", coresched_failed: "核调度设置失败",
  rootfs_quota: "系统盘上限", rootfs_quota_failed: "系统盘上限设置失败",
};
// node bookkeeping nobody needs to read on the instance page
const EVENT_HIDDEN = new Set(["swap_pinned"]);

/** The node writes some event details in English / key=value form; show them in plain Chinese. */
function eventDetail(kind: string, detail: string | null | undefined): string {
  const t = (detail ?? "").trim();
  if (!t) return "";
  let m: RegExpMatchArray | null;
  if (kind === "cpu_moved") return "借来的线程的原主人忙起来了，已换到空闲的核（不用重启）";
  if (kind === "cpu_squeezed") return "借来的线程的原主人忙起来了，暂时没有空闲核：在这几个线程上让原主人优先（限制 CPU 配额），一有空闲核就换过去";
  if (kind === "cpu_unsqueezed") return "原主人又闲下来了，解除限制";
  if (kind === "mem_idle") return "空闲 10 分钟：未用的保底内存有一半可暂借给别人，内存上限不变";
  if (kind === "mem_wake") return "忙起来了：保底内存重新全额预留，借出的部分收回";
  if (kind === "balloon_mem") {
    if ((m = t.match(/^borrowing ([\d.]+) GB$/))) return `临时多借 ${m[1]} GB`;
    if (t === "returned borrowed memory") return "借用的内存已归还";
  }
  if (kind === "rootfs_quota" && (m = t.match(/^system disk limit (\d+) GB/))) return `${m[1]} GB`;
  if (kind === "balloon_cpu") {
    if ((m = t.match(/^borrowing (\d+) threads$/))) return `临时借到 ${m[1]} 个空闲线程`;
    if (t === "returned all borrowed threads") return "借用的线程已全部归还";
  }
  if (kind === "started" && t.startsWith("gpu_mode=")) {
    const cpus = t.match(/cpus=([\d.]+)/)?.[1];
    const mem = t.match(/mem=([\d.]+)G/)?.[1];
    const gpus = [...t.matchAll(/\((\d+), (?:'whole'|(\d+)), (?:None|(\d+))\)/g)].map((g) =>
      g[2] ? `GPU${g[1]} ${mib(Number(g[2]))} / ${g[3] ?? 100}% 算力` : `GPU${g[1]} 整卡`,
    );
    const parts = [cpus ? cpuLabel(cpus) : "", mem ? `${mem} GB 内存` : "", gpus.length ? gpus.join("、") : "无 GPU"];
    if (t.includes("gpu_mode=none")) parts.push("无卡模式");
    return parts.filter(Boolean).join(" · ");
  }
  if (kind === "resized") {
    const cpus = t.match(/cpus'?[=:]\s*([\d.]+)/)?.[1];
    const mem = t.match(/mem_gb'?[=:]\s*([\d.]+)/)?.[1];
    const disk = t.match(/disk_gb'?[=:]\s*(\d+)/)?.[1];
    if (cpus || mem || disk) {
      return [cpus ? cpuLabel(cpus) : "", mem ? `${mem} GB 内存` : "", disk ? `数据盘 ${disk} GB` : ""].filter(Boolean).join(" · ");
    }
  }
  return t;
}

export default function InstanceDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [d, setD] = useState<InstanceDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState<InstanceSpec | null>(null);
  const [showPw, setShowPw] = useState(false);

  const load = useCallback(() => {
    api<InstanceDetail>(`/api/v1/instances/${params.id}`).then(setD).catch((e) => setError(e.message));
  }, [params.id]);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (!d) return <p className="text-muted">{error ?? "加载中"}</p>;
  const inst = d.instance;
  const running = inst.status === "running";
  const owner = inst.access !== "shared";
  const u = inst.usage;
  const cardMib = d.card_mib ?? DEFAULT_CARD_MIB;
  const gpuTotalMib = inst.alloc?.gpus.reduce((s, g) => s + (g.mem_limit_mib ?? cardMib), 0) ?? 0;

  function applySuggestion(field: string, to: number | GpuSpec) {
    setEdit({ ...inst.spec, [field]: to } as InstanceSpec);
  }

  return (
    <div className="space-y-6">
      {inst.node_down_since ? (
        <section className="border border-danger bg-surface p-4 text-sm text-danger">
          这台机器的节点程序从 {formatDateTime(inst.node_down_since)} 起连不上（{inst.node_error ?? "原因未知"}）：现在开不了、停不了实例，状态也可能是旧的。
        </section>
      ) : null}
      <section className="border border-line bg-surface p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-sm text-muted">
              <Link href="/instances" className="text-accent">
                我的实例
              </Link>{" "}
              · {inst.machine_name}
            </p>
            <h1 className="mt-1 text-xl font-semibold">
              {inst.name}{" "}
              <span className={cn("ml-2 px-1.5 align-middle text-xs font-normal leading-5", running ? "bg-accent text-white" : "border border-line text-muted")}>
                {STATUS_LABEL[inst.status]}
                {running && inst.gpu_mode === "none" ? " · 无卡模式" : ""}
              </span>
            </h1>
            <p className="mt-2 text-sm text-muted">{specLine(inst.spec, cardMib)}</p>
            {inst.alloc && running ? (
              <p className="mt-1 text-xs text-muted">
                分到 NUMA 节点 {inst.alloc.mems.join(",")} 上的线程 {inst.alloc.cpus.join(",")}
                {inst.alloc.cpu_quota != null ? `（和其他小实例共享，配额 ${inst.alloc.cpu_quota} 个 CPU）` : ""}
                {inst.alloc.gpus.map((g) => ` · GPU${g.index} ${g.mem_limit_mib ? `${mib(g.mem_limit_mib)} / ${g.sm_limit_pct}% 算力` : "整卡"}`).join("")}
              </p>
            ) : null}
            {running && inst.balloon?.cpu_loaned_out ? (
              <p className="mt-1 text-xs text-muted">
                CPU 空闲降配：{inst.balloon.cpu_loaned_out} 个闲着的线程暂让给了新开的实例；你一忙起来，对方会被换到别的空闲核，没有空闲核时它让你优先
              </p>
            ) : null}
            {running && inst.balloon?.cpu_on_loan ? (
              <p className="mt-1 text-xs text-muted">
                {inst.balloon.cpu_on_loan} 个线程借自一个闲着的实例：它忙起来时你会被换到空闲核
                {inst.balloon.cpu_squeezed ? `；它现在正忙而机器上没有空闲核，暂时限制在 ${inst.balloon.cpu_squeezed_cap} 个 CPU，一有空闲核就换过去并恢复` : ""}
              </p>
            ) : null}
            {running && inst.balloon && (inst.balloon.borrowed_threads || inst.balloon.lent_threads) ? (
              <p className="mt-1 text-xs text-muted">
                核调度气球：
                {inst.balloon.borrowed_threads ? `临时借到 ${inst.balloon.borrowed_threads} 个空闲线程（别人要用时收回）` : ""}
                {inst.balloon.lent_threads ? `空闲中，${inst.balloon.lent_threads} 个线程暂借给别人（你一忙立刻收回）` : ""}
              </p>
            ) : null}
            {running && inst.balloon?.mem_borrowed_gb ? (
              <p className="mt-1 text-xs text-muted">
                内存气球：保底 {inst.balloon.mem_guaranteed_gb} GB，临时多借 {inst.balloon.mem_borrowed_gb} GB（宿主机内存紧张时收回，超出保底的进程可能被结束）
              </p>
            ) : null}
            {running && inst.balloon?.mem_idle ? (
              <p className="mt-1 text-xs text-muted">
                空闲降配中：未用的保底内存里最多 {inst.balloon.mem_idle_lendable_gb} GB 可暂借给别人；内存上限不变，你一用 CPU 就恢复全额保底
              </p>
            ) : null}
            {inst.spec.image ? <p className="mt-1 text-xs text-muted">镜像 {inst.spec.image}</p> : null}
            {inst.note ? <p className="mt-2 text-sm text-danger">{inst.note}</p> : null}
          </div>
          {owner ? (
          <div>
            <div className="flex flex-wrap gap-2">
              {running ? (
                <button className={btnGhost} disabled={busy} onClick={() => window.confirm("关机会结束实例里正在跑的程序（系统盘和数据盘的文件都保留），确定关机？") && run(() => api(`/api/v1/instances/${inst.id}/stop`, { method: "POST" }))}>
                  关机
                </button>
              ) : (
                <>
                  <button className={btnPrimary} disabled={busy} onClick={() => run(() => api(`/api/v1/instances/${inst.id}/start`, { method: "POST", body: JSON.stringify({ gpu_mode: "normal" }) }))}>
                    开机
                  </button>
                  {inst.spec.gpu.count > 0 ? (
                    <button className={btnGhost} disabled={busy} onClick={() => run(() => api(`/api/v1/instances/${inst.id}/start`, { method: "POST", body: JSON.stringify({ gpu_mode: "none" }) }))}>
                      无卡开机
                    </button>
                  ) : null}
                  <button className={btnGhost} disabled={busy} onClick={() => setEdit(inst.spec)}>
                    改配置
                  </button>
                </>
              )}
            </div>
          </div>
          ) : (
            <div className="text-sm text-muted">
              {inst.owner_name} 共享给你：可以连接使用；开关机、改配置由对方操作
            </div>
          )}
        </div>
        {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
        {owner ? (
          <div className="mt-4 border-t border-line pt-4">
            {running ? <StopAtControl inst={inst} onSaved={load} /> : <SaveImage inst={inst} onSaved={load} />}
          </div>
        ) : null}
      </section>

      {owner && edit && !running ? (
        <section className="border border-line bg-surface p-6">
          <h2 className="font-medium">改配置（关机状态下）</h2>
          <div className="mt-3 grid gap-4 sm:grid-cols-4">
            <label className="text-sm">
              CPU 线程
              <input className={fieldClass} type="number" min={CPU_MIN} step="any" value={edit.cpus} onChange={(e) => setEdit({ ...edit, cpus: Number(e.target.value) < CPU_MIN ? CPU_MIN : Number(e.target.value) })} />
            </label>
            <label className="text-sm">
              内存 GB
              <input className={fieldClass} type="number" min={MEM_MIN} step={MEM_STEP} value={edit.mem_gb} onChange={(e) => setEdit({ ...edit, mem_gb: Number(e.target.value) })} />
            </label>
            <label className="text-sm">
              数据盘 GB（只能扩）
              <input className={fieldClass} type="number" min={inst.spec.disk_gb} value={edit.disk_gb} onChange={(e) => setEdit({ ...edit, disk_gb: Number(e.target.value) })} />
            </label>
            <div className="sm:col-span-4">
              <GpuPicker value={edit.gpu} onChange={(gpu) => setEdit({ ...edit, gpu })} cardMib={cardMib} limits={d.gpu_limits} nCards={d.n_cards || Math.max(1, inst.spec.gpu.count)} />
            </div>
          </div>
          <div className="mt-4 flex gap-2">
            <button
              className={btnPrimary}
              disabled={busy}
              onClick={() => run(async () => {
                await api(`/api/v1/instances/${inst.id}/spec`, { method: "PUT", body: JSON.stringify(edit) });
                setEdit(null);
              })}
            >
              保存
            </button>
            <button className={btnGhost} onClick={() => setEdit(null)}>
              取消
            </button>
          </div>
        </section>
      ) : null}

      <section className="border border-line bg-surface p-6">
        <h2 className="font-medium">连接</h2>
        {inst.ports ? (
          <div className="mt-3 space-y-2 text-sm">
            {sshCommands(inst).map((c) => (
              <div key={c}>
                <code className="bg-canvas px-2 py-1">{c}</code>
                <Copy text={c} />
              </div>
            ))}
            <div>
              root 密码：<code className="bg-canvas px-2 py-1">{showPw ? inst.password : "••••••••••••"}</code>
              <button className="ml-2 text-xs text-accent" onClick={() => setShowPw(!showPw)}>
                {showPw ? "隐藏" : "显示"}
              </button>
              {inst.password ? <Copy text={inst.password} /> : null}
            </div>
            {inst.jupyter === false ? (
              <div className="text-muted">JupyterLab：这个实例里没有装 Jupyter（精简测试镜像）。要用的话，可以用默认镜像新建实例，或者在实例里把 JupyterLab 装到 /opt/venv 以后重启实例。</div>
            ) : null}
            {(inst.jupyter === false ? [] : jupyterUrls(inst)).map((url) => (
              <div key={url}>
                JupyterLab：
                <a className="text-accent" href={url} target="_blank" rel="noreferrer">
                  {url.replace(/token=.*/, "token=…")}
                </a>
              </div>
            ))}
            <div className="text-muted">
              自定义服务（TensorBoard 等）：实例里监听 6006 端口，外面访问 {inst.connect_hosts[0] ?? "<机器地址>"}:{inst.ports.app}
            </div>
            <div className="text-muted">
              数据盘挂在 /root/data（{inst.data_disk ? `已用 ${inst.data_disk.used_gb} / ${inst.data_disk.size_gb} GB` : `${inst.spec.disk_gb} GB`}）；系统盘的改动关机后也保留。HF 下载默认走 hf-mirror。pip 和 apt 默认先走这台机器上的本地缓存：同一个包任何实例下过一次，以后都直接从本机拿，上游是清华源。
            </div>
          </div>
        ) : (
          <p className="mt-2 text-sm text-muted">还没分配端口</p>
        )}
      </section>

      {owner ? <InstanceFiles iid={inst.id} /> : null}

      {running && u ? (
        <section className="border border-line bg-surface p-6">
          <h2 className="font-medium">用量（最近 {Math.round(u.window_s / 60)} 分钟）</h2>
          <div className="mt-4 space-y-4">
            <Meter label="CPU" stat={{ ...u.cpu_pct, now: u.cpu_pct.now / 100, peak: u.cpu_pct.peak / 100 }} total={inst.alloc?.cpu_quota ?? inst.alloc?.cpus.length ?? inst.spec.cpus} fmt={(v) => `${v.toFixed(inst.spec.cpus < 1 ? 2 : 1)} 线程`} />
            <Meter label="内存" stat={u.mem_gb} total={inst.alloc?.mem_gb ?? inst.spec.mem_gb} fmt={(v) => `${v.toFixed(1)} GB`} />
            {inst.alloc?.gpus.length ? (
              <>
                <Meter label="显存" stat={u.gpu_mem_mib} total={gpuTotalMib} fmt={mib} />
                <Meter label="GPU 算力" stat={u.gpu_sm_pct} total={100} fmt={(v) => `${v.toFixed(0)}%`} />
              </>
            ) : null}
            <p className="text-xs text-muted">{u.rootfs_limit_gb
                ? `系统盘已用 ${u.rootfs_gb} / ${u.rootfs_limit_gb} GB（写满后报磁盘已满，大文件放 /root/data）`
                : `系统盘已写入 ${u.rootfs_gb} GB（建议不超过 50 GB，大文件放 /root/data）`}</p>
          </div>
        </section>
      ) : null}

      <UsageCharts iid={inst.id} hasGpu={(inst.alloc?.gpus.length ?? inst.spec.gpu.count) > 0} running={running} />

      {owner && d.sharing ? <SharingForm iid={inst.id} sharing={d.sharing} onSaved={load} /> : null}

      {owner ? (
      <section className="border border-line bg-surface p-6">
        <h2 className="font-medium">配置建议</h2>
        {d.suggestions.length === 0 ? (
          <p className="mt-2 text-sm text-muted">开机跑满 15 分钟后，按实际用量给出升降配建议。</p>
        ) : (
          <ul className="mt-3 space-y-2 text-sm">
            {d.suggestions.map((s) => (
              <li key={s.field + JSON.stringify(s.to)} className="flex flex-wrap items-center gap-3">
                <span>
                  {s.field === "cpus" ? `CPU ${cpuLabel(s.from as number)} → ${cpuLabel(s.to as number)}` : s.field === "mem_gb" ? `内存 ${s.from} → ${s.to} GB` : `GPU ${gpuLabel(s.from as GpuSpec, cardMib)} → ${gpuLabel(s.to as GpuSpec, cardMib)}`}
                </span>
                <span className="text-muted">{s.why}</span>
                {!running ? (
                  <button className="text-accent" onClick={() => applySuggestion(s.field, s.to)}>
                    按这个改
                  </button>
                ) : (
                  <span className="text-xs text-muted">（关机后可改）</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      ) : null}

      <section className="border border-line bg-surface p-6">
        <div className="flex items-center justify-between">
          <h2 className="font-medium">记录</h2>
          {owner ? (
          <button
            className="text-sm text-danger"
            disabled={busy}
            onClick={() => {
              if (!confirm("释放后系统盘和数据盘都会删除，不能恢复。确定释放？")) return;
              run(async () => {
                await api(`/api/v1/instances/${inst.id}`, { method: "DELETE" });
                router.push("/instances");
              });
            }}
          >
            释放实例
          </button>
          ) : null}
        </div>
        <ul className="mt-3 space-y-1 text-sm">
          {d.events.filter((e) => !EVENT_HIDDEN.has(e.kind)).map((e) => (
            <li key={e.ts + e.kind} className="flex flex-wrap gap-x-3">
              <span className="shrink-0 text-muted">{formatDateTime(new Date(e.ts * 1000))}</span>
              <span className="shrink-0">{EVENT_LABEL[e.kind] ?? e.kind}</span>
              <span className="min-w-0 break-all text-muted">{eventDetail(e.kind, e.detail)}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
