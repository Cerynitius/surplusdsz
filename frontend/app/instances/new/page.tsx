"use client";

import { Suspense, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { btnGhost, btnPrimary, cn, fieldClass } from "@/lib/cn";
import { DEFAULT_CARD_MIB, credits, gpuFrac, gpuLabel } from "@/lib/instances";
import { GpuPicker } from "@/components/gpu-picker";
import type { Instance, InstanceSpec, Machine, MachineImages, OndemandInfo, Recommendation, User } from "@/lib/types";

const PARAM_FIELDS: Record<string, { key: string; label: string; type: "number" | "select"; options?: [string, string][]; def: string }[]> = {
  cpu_batch: [{ key: "threads", label: "要多少线程", type: "number", def: "16" }],
  llm_infer: [
    { key: "model_b", label: "模型参数量（B）", type: "number", def: "7" },
    { key: "quant", label: "精度", type: "select", options: [["fp16", "fp16"], ["int8", "int8"], ["int4", "int4（GPTQ / AWQ / GGUF Q4）"]], def: "fp16" },
  ],
  llm_finetune: [
    { key: "model_b", label: "模型参数量（B）", type: "number", def: "7" },
    { key: "method", label: "方法", type: "select", options: [["qlora", "QLoRA（4-bit）"], ["lora", "LoRA（fp16）"], ["full", "全参数"]], def: "qlora" },
  ],
  train_small: [{ key: "model_m", label: "模型参数量（M）", type: "number", def: "100" }],
};

function NewInstance() {
  const router = useRouter();
  const search = useSearchParams();
  const [machines, setMachines] = useState<Machine[]>([]);
  const [machineId, setMachineId] = useState<string>(search.get("machine") ?? "");
  const [info, setInfo] = useState<OndemandInfo | null>(null);
  const [workload, setWorkload] = useState("notebook");
  const [params, setParams] = useState<Record<string, string>>({});
  const [rec, setRec] = useState<Recommendation | null>(null);
  const [spec, setSpec] = useState<InstanceSpec>({ cpus: 4, mem_gb: 16, gpu: { count: 1, mem_mib: 3712, sm_pct: 0 }, disk_gb: 50 });
  const [name, setName] = useState("");
  const [pubkey, setPubkey] = useState("");
  const [idle, setIdle] = useState("0");
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [images, setImages] = useState<MachineImages | null>(null);
  // "" = the machine's default image; kept apart from spec so a new recommendation does not reset it
  const [image, setImage] = useState<string>(search.get("image") ?? "");
  const [accountKeys, setAccountKeys] = useState(0);

  useEffect(() => {
    api<Machine[]>("/api/v1/machines").then((ms) => {
      const od = ms.filter((m) => m.on_demand);
      setMachines(od);
      if (!machineId && od.length) setMachineId(od[0].id);
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!machineId) return;
    setInfo(null);
    api<OndemandInfo>(`/api/v1/machines/${machineId}/ondemand`).then(setInfo).catch((e) => setError(e.message));
    setImages(null);
    api<MachineImages>(`/api/v1/machines/${machineId}/images`).then(setImages).catch(() => setImages(null));
  }, [machineId]);

  useEffect(() => {
    api<User>("/api/v1/auth/me")
      .then((u) => setAccountKeys((u.ssh_pubkeys ?? "").split("\n").filter((l) => l.trim()).length))
      .catch(() => setAccountKeys(0));
  }, []);

  // defaults for the workload's parameters
  useEffect(() => {
    const p: Record<string, string> = {};
    for (const f of PARAM_FIELDS[workload] ?? []) p[f.key] = f.def;
    setParams(p);
  }, [workload]);

  useEffect(() => {
    if (!machineId || !info) return;
    const body = {
      machine_id: machineId,
      workload,
      params: Object.fromEntries(Object.entries(params).map(([k, v]) => [k, isNaN(Number(v)) ? v : Number(v)])),
    };
    const t = setTimeout(() => {
      api<Recommendation>("/api/v1/recommend", { method: "POST", body: JSON.stringify(body) })
        .then((r) => {
          setRec(r);
          setSpec(r.spec);
        })
        .catch((e) => setError(e.message));
    }, 250);
    return () => clearTimeout(t);
  }, [machineId, info, workload, params]);

  const gpus = info?.node.gpus ?? [];
  const cardMib = gpus.length ? Math.min(...gpus.map((g) => g.memory_mib)) : DEFAULT_CARD_MIB;
  const ctx = info?.node.gpu_limits?.ctx_mib ?? 384;
  const cap = info?.node.capacity;
  const rate = useMemo(() => {
    if (!info) return 0;
    return spec.cpus * info.prices.cpu + spec.mem_gb * info.prices.mem + gpuFrac(spec.gpu, cardMib, ctx) * info.prices.gpu;
  }, [spec, info, cardMib, ctx]);

  async function create() {
    if (!machineId) return;
    setCreating(true);
    setError(null);
    try {
      const inst = await api<Instance>("/api/v1/instances", {
        method: "POST",
        body: JSON.stringify({
          machine_id: machineId,
          name: name.trim() || `${workload}-${new Date().toISOString().slice(5, 16).replace(/[-T:]/g, "")}`,
          spec: { ...spec, image: image || undefined },
          workload,
          ssh_pubkey: pubkey.trim() || null,
          idle_stop_hours: Number(idle) || 0,
        }),
      });
      router.push(`/instances/${inst.id}`);
    } catch (e) {
      setError((e as Error).message);
      setCreating(false);
    }
  }

  const freeCpus = cap ? cap.cpus_total - cap.cpus_used : 0;
  const freeMem = cap ? cap.mem_total_gb - cap.mem_used_gb : 0;

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
      <div className="space-y-6">
        <h1 className="text-xl font-semibold">创建实例</h1>

        <section className="border border-line bg-white p-5">
          <label className="text-sm">
            机器
            <select className={fieldClass} value={machineId} onChange={(e) => setMachineId(e.target.value)}>
              {machines.length === 0 ? <option value="">没有开按量实例的机器</option> : null}
              {machines.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} · {m.cpu_model} · {m.gpu_model ?? "无 GPU"}
                </option>
              ))}
            </select>
          </label>
          {cap ? (
            <p className="mt-2 text-xs text-muted">
              现在空闲：{freeCpus}/{cap.cpus_total} 线程 · {freeMem}/{cap.mem_total_gb} GB 内存 ·{" "}
              {gpus
                .map((g) => (g.whole_taken ? `GPU${g.index} 整卡已占用` : `GPU${g.index} 剩 ${(g.free_mem_mib / 1024).toFixed(1)} GB / ${g.free_sm_pct}% 算力`))
                .join("，") || "无 GPU"}
            </p>
          ) : null}
        </section>

        <section className="border border-line bg-white p-5">
          <h2 className="font-medium">要跑什么</h2>
          <div className="mt-3 flex flex-wrap gap-2">
            {Object.entries(info?.workloads ?? {}).map(([k, label]) => (
              <button key={k} className={cn(workload === k ? btnPrimary : btnGhost, "px-3 py-1.5")} onClick={() => setWorkload(k)}>
                {label}
              </button>
            ))}
          </div>
          {(PARAM_FIELDS[workload] ?? []).length ? (
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              {PARAM_FIELDS[workload].map((f) => (
                <label key={f.key} className="text-sm">
                  {f.label}
                  {f.type === "select" ? (
                    <select className={fieldClass} value={params[f.key] ?? f.def} onChange={(e) => setParams({ ...params, [f.key]: e.target.value })}>
                      {f.options!.map(([v, l]) => (
                        <option key={v} value={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input className={fieldClass} type="number" min="0" step="any" value={params[f.key] ?? f.def} onChange={(e) => setParams({ ...params, [f.key]: e.target.value })} />
                  )}
                </label>
              ))}
            </div>
          ) : null}
          {rec ? (
            <div className="mt-4 text-sm">
              <div className="font-medium">推荐：{rec.spec.cpus} 线程 · {rec.spec.mem_gb} GB · {gpuLabel(rec.spec.gpu, cardMib)} · 数据盘 {rec.spec.disk_gb} GB</div>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-muted">
                {rec.reasons.map((r) => (
                  <li key={r}>{r}</li>
                ))}
              </ul>
              {rec.warnings.length ? (
                <ul className="mt-2 list-disc space-y-1 pl-5 text-danger">
                  {rec.warnings.map((r) => (
                    <li key={r}>{r}</li>
                  ))}
                </ul>
              ) : null}
              {!rec.fits_now ? <p className="mt-2 text-danger">现在放不下：{rec.blockers.join("；")}</p> : null}
            </div>
          ) : null}
        </section>

        <section className="border border-line bg-white p-5">
          <h2 className="font-medium">镜像</h2>
          <p className="mt-1 text-xs text-muted">系统盘从这个镜像开始。自己的镜像在实例关机后用「保存镜像」得到，只能在保存它的机器上用。</p>
          <select className={cn(fieldClass, "mt-3")} value={image} onChange={(e) => setImage(e.target.value)}>
            <option value="">默认：{images?.default ?? "节点默认镜像"}</option>
            {images?.base.filter((b) => b.tag !== images.default).map((b) => (
              <option key={b.tag} value={b.tag}>
                基础镜像：{b.title ?? b.tag}（{b.size_gb} GB）
              </option>
            ))}
            {images?.mine.filter((m) => m.status === "ready").map((m) => (
              <option key={m.id} value={m.tag}>
                我的镜像：{m.name}（来自 {m.source_name ?? "实例"}，{m.size_gb ?? "?"} GB）
              </option>
            ))}
          </select>
          {images && images.mine.some((m) => m.status === "saving") ? (
            <p className="mt-2 text-xs text-muted">还有镜像在保存中，保存好后出现在这里。</p>
          ) : null}
        </section>

        <section className="border border-line bg-white p-5">
          <h2 className="font-medium">配置（可改）</h2>
          <div className="mt-3 grid gap-4 sm:grid-cols-2">
            <label className="text-sm">
              CPU 线程
              <input className={fieldClass} type="number" min="1" max={cap?.cpus_total} value={spec.cpus} onChange={(e) => setSpec({ ...spec, cpus: Number(e.target.value) })} />
            </label>
            <label className="text-sm">
              内存 GB
              <input className={fieldClass} type="number" min="1" max={cap?.mem_total_gb} value={spec.mem_gb} onChange={(e) => setSpec({ ...spec, mem_gb: Number(e.target.value) })} />
            </label>
            <label className="text-sm">
              数据盘 GB（挂在 /root/data，只能扩不能缩）
              <input className={fieldClass} type="number" min="1" max="500" value={spec.disk_gb} onChange={(e) => setSpec({ ...spec, disk_gb: Number(e.target.value) })} />
            </label>
            <div className="sm:col-span-2">
              <GpuPicker value={spec.gpu} onChange={(gpu) => setSpec({ ...spec, gpu })} cardMib={cardMib} limits={info?.node.gpu_limits} nCards={gpus.length} gpus={gpus} />
            </div>
          </div>
        </section>

        <section className="border border-line bg-white p-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="text-sm">
              名称
              <input className={fieldClass} value={name} maxLength={60} placeholder="不填自动起名" onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="text-sm">
              空闲多久自动关机（小时，0 = 不自动关）
              <input className={fieldClass} type="number" min="0" step="0.5" value={idle} onChange={(e) => setIdle(e.target.value)} />
            </label>
          </div>
          <label className="mt-4 block text-sm">
            SSH 公钥（可选，不填就用密码登录{accountKeys ? `；账号里的 ${accountKeys} 个公钥会自动加上` : "；也可以在「资料」里设账号公钥，之后每个新实例都带上"}）
            <textarea className={fieldClass} rows={2} value={pubkey} onChange={(e) => setPubkey(e.target.value)} placeholder="ssh-ed25519 AAAA..." />
          </label>
        </section>
      </div>

      <aside className="h-fit border border-line bg-white p-5 lg:sticky lg:top-20">
        <div className="text-sm text-muted">按量价格</div>
        <div className="mt-1 text-2xl font-semibold">{credits(rate, 3)} <span className="text-sm font-normal text-muted">积分/小时</span></div>
        {info ? (
          <div className="mt-3 space-y-1 text-xs text-muted">
            <div>CPU {info.prices.cpu}/线程·时 · 内存 {info.prices.mem}/GB·时 · GPU {info.prices.gpu}/卡·时</div>
            <div>{info.is_owner ? "这是你自己的机器，不扣积分" : `余额 ${credits(info.balance)}，够跑约 ${rate > 0 ? (info.balance / rate).toFixed(1) : "∞"} 小时`}</div>
            <div>只在开机时计费；积分用完会自动关机</div>
          </div>
        ) : null}
        {error ? <p className="mt-3 text-sm text-danger">{error}</p> : null}
        <button className={cn(btnPrimary, "mt-4 w-full")} disabled={!machineId || creating} onClick={create}>
          {creating ? "创建中…" : "创建并开机"}
        </button>
      </aside>
    </div>
  );
}

export default function NewInstancePage() {
  return (
    <Suspense fallback={<p className="text-muted">加载中</p>}>
      <NewInstance />
    </Suspense>
  );
}
