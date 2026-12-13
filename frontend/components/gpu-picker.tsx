"use client";

import { fieldClass } from "@/lib/cn";
import { DEFAULT_CARD_MIB, DEFAULT_GPU_LIMITS, gpuFrac, sliceMib, sliceSm } from "@/lib/instances";
import type { GpuLimits, GpuSpec, NodeGpu } from "@/lib/types";

type Mode = "none" | "slice" | "whole";

const STEP_MIB = 256;
// number box next to a slider: the field look without fieldClass's full width
const numBox = "w-24 shrink-0 rounded-none border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent";

function modeOf(g: GpuSpec, cardMib: number): Mode {
  if (g.count <= 0) return "none";
  if (g.count > 1 || sliceMib(g, cardMib) === null) return "whole";
  return "slice";
}

/** GPU part of an instance spec: none, a slice of any size (memory MiB + SM %), or whole cards. */
export function GpuPicker({
  value,
  onChange,
  cardMib = DEFAULT_CARD_MIB,
  limits,
  nCards,
  gpus,
}: {
  value: GpuSpec;
  onChange: (g: GpuSpec) => void;
  cardMib?: number;
  limits?: GpuLimits | null;
  nCards: number;
  gpus?: NodeGpu[];
}) {
  const lim = { ...DEFAULT_GPU_LIMITS, max_mem_mib: cardMib - DEFAULT_GPU_LIMITS.ctx_mib, ...(limits ?? {}) };
  const mode = modeOf(value, cardMib);
  const mem = sliceMib(value, cardMib, lim.ctx_mib) ?? Math.floor((cardMib - 4 * lim.ctx_mib) / 4);
  const autoSm = !value.sm_pct;
  const sm = sliceSm({ ...value, count: 1, mem_mib: mem }, cardMib, lim.ctx_mib);
  const set = (g: GpuSpec) => onChange({ count: g.count, mem_mib: g.mem_mib ?? 0, sm_pct: g.sm_pct ?? 0 });
  const presets = [
    { label: "1/4 卡", mem: Math.floor((cardMib - 4 * lim.ctx_mib) / 4), sm: 25 },
    { label: "1/2 卡", mem: Math.floor((cardMib - 4 * lim.ctx_mib) / 2), sm: 50 },
  ];
  // what one more slice could get on the emptiest card right now
  const best = gpus?.length ? gpus.reduce((a, b) => (b.free_mem_mib > a.free_mem_mib ? b : a)) : null;

  return (
    <div className="text-sm">
      <span>GPU</span>
      <select
        className={fieldClass}
        value={mode === "whole" ? `whole:${value.count}` : mode}
        onChange={(e) => {
          const v = e.target.value;
          if (v === "none") set({ count: 0 });
          else if (v === "slice") set({ count: 1, mem_mib: presets[0].mem, sm_pct: 0 });
          else set({ count: Number(v.split(":")[1]), mem_mib: 0, sm_pct: 0 });
        }}
      >
        <option value="none">不要 GPU</option>
        <option value="slice">切一部分（显存、算力随意填）</option>
        {Array.from({ length: Math.max(nCards, 1) }, (_, i) => i + 1).map((n) => (
          <option key={n} value={`whole:${n}`}>
            {n} 张整卡（{((n * cardMib) / 1024).toFixed(0)} GB）
          </option>
        ))}
      </select>

      {mode === "slice" ? (
        <div className="mt-3 space-y-3">
          <label className="block">
            显存 {(mem / 1024).toFixed(2)} GB
            <span className="ml-2 text-xs text-muted">
              {(lim.min_mem_mib / 1024).toFixed(0)}–{(lim.max_mem_mib / 1024).toFixed(1)} GB
            </span>
            <div className="mt-1 flex items-center gap-3">
              <input
                type="range"
                className="min-w-0 flex-1 accent-accent"
                min={lim.min_mem_mib}
                max={lim.max_mem_mib}
                step={STEP_MIB}
                value={mem}
                onChange={(e) => set({ count: 1, mem_mib: Number(e.target.value), sm_pct: value.sm_pct })}
              />
              <input
                type="number"
                className={numBox}
                min={lim.min_mem_mib / 1024}
                max={lim.max_mem_mib / 1024}
                step="0.25"
                value={Number((mem / 1024).toFixed(2))}
                onChange={(e) => set({ count: 1, mem_mib: Math.round(Number(e.target.value) * 1024), sm_pct: value.sm_pct })}
              />
            </div>
          </label>
          <div>
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={autoSm} onChange={(e) => set({ count: 1, mem_mib: mem, sm_pct: e.target.checked ? 0 : sm })} />
              算力跟显存同比例{autoSm ? `（${sm}%）` : ""}
            </label>
            {!autoSm ? (
              <div className="mt-1 flex items-center gap-3">
                <input
                  type="range"
                  className="min-w-0 flex-1 accent-accent"
                  min={lim.min_sm_pct}
                  max={100}
                  step={5}
                  value={sm}
                  onChange={(e) => set({ count: 1, mem_mib: mem, sm_pct: Number(e.target.value) })}
                />
                <input
                  type="number"
                  className={numBox}
                  min={lim.min_sm_pct}
                  max={100}
                  value={sm}
                  onChange={(e) => set({ count: 1, mem_mib: mem, sm_pct: Number(e.target.value) })}
                />
              </div>
            ) : null}
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
            {presets.map((p) => (
              <button key={p.label} type="button" className="text-accent" onClick={() => set({ count: 1, mem_mib: p.mem, sm_pct: p.sm })}>
                {p.label}
              </button>
            ))}
            <span>占 {gpuFrac({ count: 1, mem_mib: mem, sm_pct: value.sm_pct }, cardMib, lim.ctx_mib).toFixed(2)} 张卡（显存、算力取占比大的那个）</span>
          </div>
          {best ? (
            <p className="text-xs text-muted">
              现在剩得最多的是 GPU{best.index}：{(best.free_mem_mib / 1024).toFixed(1)} GB / {best.free_sm_pct}% 算力
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
