"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { btnPrimary, fieldClass } from "@/lib/cn";
import type { NodeConfig } from "@/lib/types";

/** Owner-only: hook this machine up to its surplus-node agent and set hourly prices. */
export function NodeConfigForm({ machineId }: { machineId: string }) {
  const [cfg, setCfg] = useState<NodeConfig | null>(null);
  const [token, setToken] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api<NodeConfig>(`/api/v1/machines/${machineId}/node`).then(setCfg).catch((e) => setMsg(e.message));
  }, [machineId]);

  if (!cfg) return msg ? <p className="text-sm text-danger">{msg}</p> : null;

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const next = await api<NodeConfig>(`/api/v1/machines/${machineId}/node`, {
        method: "PUT",
        body: JSON.stringify({ ...cfg, node_token: token || null }),
      });
      setCfg(next);
      setToken("");
      setMsg("已保存");
    } catch (err) {
      setMsg((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const num = (k: "price_cpu" | "price_mem" | "price_gpu") => (e: React.ChangeEvent<HTMLInputElement>) =>
    setCfg({ ...cfg!, [k]: Number(e.target.value) });

  return (
    <form className="mt-8 space-y-4 border border-line bg-white p-6" onSubmit={save}>
      <h2 className="font-medium">按量实例</h2>
      <p className="text-sm text-muted">
        机器上跑 surplus-node 后，成员可以随时开容器实例，按开机时长扣积分，积分记到你名下。日历预约照常可用。
      </p>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={cfg.on_demand} onChange={(e) => setCfg({ ...cfg, on_demand: e.target.checked })} />
        开放按量实例
      </label>
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="text-sm">
          节点程序地址
          <input className={fieldClass} value={cfg.node_url ?? ""} placeholder="http://127.0.0.1:7700" onChange={(e) => setCfg({ ...cfg, node_url: e.target.value })} />
        </label>
        <label className="text-sm">
          节点令牌 {cfg.has_token ? "（已设置，留空不改）" : ""}
          <input className={fieldClass} type="password" value={token} onChange={(e) => setToken(e.target.value)} />
        </label>
      </div>
      <label className="block text-sm">
        成员连接用的地址（逗号分隔，例如局域网 IP 和 tailnet 名字）
        <input className={fieldClass} value={cfg.connect_hosts ?? ""} onChange={(e) => setCfg({ ...cfg, connect_hosts: e.target.value })} />
      </label>
      <div className="grid gap-4 sm:grid-cols-3">
        <label className="text-sm">
          每线程每小时
          <input className={fieldClass} type="number" step="any" min="0" value={cfg.price_cpu} onChange={num("price_cpu")} />
        </label>
        <label className="text-sm">
          每 GB 内存每小时
          <input className={fieldClass} type="number" step="any" min="0" value={cfg.price_mem} onChange={num("price_mem")} />
        </label>
        <label className="text-sm">
          每张整卡每小时（切片按比例）
          <input className={fieldClass} type="number" step="any" min="0" value={cfg.price_gpu} onChange={num("price_gpu")} />
        </label>
      </div>
      <button className={btnPrimary} disabled={busy}>
        保存
      </button>
      {msg ? <p className="text-sm">{msg}</p> : null}
    </form>
  );
}
