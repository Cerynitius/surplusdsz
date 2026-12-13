"use client";

import { useAuth } from "@/components/auth-provider";

import { useMemo, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { btnGhost, btnPrimary, fieldClass } from "@/lib/cn";
import { WEEKDAYS, type AvailabilityWindow, type Machine, type MachineKind } from "@/lib/types";

type FormState = {
  name: string;
  kind: MachineKind;
  cpu_model: string;
  cpu_cores: string;
  memory_gb: string;
  gpu_model: string;
  gpu_count: string;
  location: string;
  disk: string;
  os_name: string;
  notes: string;
  how_to_connect: string;
  auto_approve: boolean;
  bookable: boolean;
  is_active: boolean;
  cuda_version: string;
  is_vps: boolean;
  has_python: boolean;
  has_conda: boolean;
  has_cuda: boolean;
  windows: Array<{ weekday: number; start_time: string; end_time: string; repeat: "weekly" | "daily" }>;
};

const emptyWindow = { weekday: 0, start_time: "22:00", end_time: "08:00", repeat: "weekly" as const };

function fromMachine(machine?: Machine, windows?: AvailabilityWindow[]): FormState {
  return {
    name: machine?.name ?? "",
    kind: machine?.kind ?? "cpu",
    cpu_model: machine?.cpu_model ?? "",
    cpu_cores: machine ? String(machine.cpu_cores) : "8",
    memory_gb: machine ? String(machine.memory_gb) : "32",
    gpu_model: machine?.gpu_model ?? "",
    gpu_count: machine?.gpu_count ? String(machine.gpu_count) : "1",
    location: machine?.location ?? "",
    disk: machine?.disk ?? "",
    os_name: machine?.os_name ?? "",
    notes: machine?.notes ?? "",
    how_to_connect: machine?.how_to_connect ?? "",
    auto_approve: machine?.auto_approve ?? false,
    bookable: machine?.bookable ?? true,
    is_active: machine?.is_active ?? true,
    cuda_version: machine?.cuda_version ?? "",
    is_vps: machine?.is_vps ?? false,
    has_python: machine?.has_python ?? false,
    has_conda: machine?.has_conda ?? false,
    has_cuda: machine?.has_cuda ?? false,
    windows:
      windows && windows.length
        ? windows.map((w) => ({
            weekday: w.weekday >= 7 ? 0 : w.weekday,
            start_time: w.start_time,
            end_time: w.end_time,
            repeat: w.repeat === "daily" || w.weekday >= 7 ? "daily" : "weekly",
          }))
        : [{ ...emptyWindow }],
  };
}

export function MachineForm({
  machineId,
  initial,
  initialWindows,
}: {
  machineId?: string;
  initial?: Machine;
  initialWindows?: AvailabilityWindow[];
}) {
  const { user } = useAuth();
  const lockedByAdmin = !!initial?.admin_disabled && !user?.is_admin;
  const [form, setForm] = useState<FormState>(() => fromMachine(initial, initialWindows));
  const [error, setError] = useState<string | null>(null);
  const [ok, setOk] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const needsGpu = form.kind === "gpu" || form.kind === "mixed";

  const payload = useMemo(
    () => ({
      name: form.name.trim(),
      kind: form.kind,
      cpu_model: form.cpu_model.trim(),
      cpu_cores: Number(form.cpu_cores),
      memory_gb: Number(form.memory_gb),
      gpu_model: needsGpu ? form.gpu_model.trim() : form.gpu_model.trim() || null,
      gpu_count: needsGpu ? Number(form.gpu_count) : form.gpu_count ? Number(form.gpu_count) : null,
      location: form.location.trim() || null,
      disk: form.disk.trim() || null,
      os_name: form.os_name.trim() || null,
      notes: form.notes.trim() || null,
      how_to_connect: form.how_to_connect.trim() || null,
      auto_approve: form.auto_approve,
      bookable: form.bookable,
      timezone: "Asia/Shanghai",
      cuda_version: form.cuda_version.trim() || null,
      is_vps: form.is_vps,
      has_python: form.has_python,
      has_conda: form.has_conda,
      has_cuda: form.has_cuda,
      windows: form.windows,
    }),
    [form, needsGpu],
  );

  function field<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }));
  }

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setOk(null);
    try {
      if (machineId) {
        const { windows, ...patch } = payload;
        await api(`/api/v1/machines/${machineId}`, {
          method: "PATCH",
          body: JSON.stringify({ ...patch, is_active: form.is_active }),
        });
        await api(`/api/v1/machines/${machineId}/availability`, {
          method: "PUT",
          body: JSON.stringify({ windows }),
        });
        setOk("已保存");
      } else {
        const created = await api<Machine>("/api/v1/machines", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        window.location.href = `/me/machines/${created.id}`;
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-6">
      <section className="border border-line bg-surface p-5">
        <h2 className="font-medium">规格</h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="block text-sm">
            名称
            <input
              required
              className={fieldClass}
              value={form.name}
              onChange={(e) => field("name", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            分类
            <select
              className={fieldClass}
              value={form.kind}
              onChange={(e) => field("kind", e.target.value as MachineKind)}
            >
              <option value="cpu">纯 CPU</option>
              <option value="gpu">纯 GPU</option>
              <option value="mixed">混合</option>
            </select>
          </label>
          <label className="block text-sm">
            CPU 型号
            <input
              required
              className={fieldClass}
              value={form.cpu_model}
              onChange={(e) => field("cpu_model", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            CPU 核数
            <input
              required
              type="number"
              min={1}
              className={fieldClass}
              value={form.cpu_cores}
              onChange={(e) => field("cpu_cores", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            内存 GB
            <input
              required
              type="number"
              min={1}
              className={fieldClass}
              value={form.memory_gb}
              onChange={(e) => field("memory_gb", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            位置
            <input
              className={fieldClass}
              value={form.location}
              onChange={(e) => field("location", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            GPU 型号
            <input
              required={needsGpu}
              className={fieldClass}
              value={form.gpu_model}
              onChange={(e) => field("gpu_model", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            GPU 数量
            <input
              required={needsGpu}
              type="number"
              min={1}
              className={fieldClass}
              value={form.gpu_count}
              onChange={(e) => field("gpu_count", e.target.value)}
            />
          </label>
          <label className="block text-sm">
            磁盘
            <input className={fieldClass} value={form.disk} onChange={(e) => field("disk", e.target.value)} />
          </label>
          <label className="block text-sm">
            系统
            <input className={fieldClass} value={form.os_name} onChange={(e) => field("os_name", e.target.value)} />
          </label>
          <label className="block text-sm">
            CUDA 版本
            <input
              className={fieldClass}
              placeholder="如 12.4"
              value={form.cuda_version}
              onChange={(e) => field("cuda_version", e.target.value)}
            />
          </label>
        </div>
        <div className="mt-4 flex flex-wrap gap-6 text-sm">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.is_vps} onChange={(e) => field("is_vps", e.target.checked)} />
            VPS
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.has_python} onChange={(e) => field("has_python", e.target.checked)} />
            Python
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.has_conda} onChange={(e) => field("has_conda", e.target.checked)} />
            Conda
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.has_cuda} onChange={(e) => field("has_cuda", e.target.checked)} />
            CUDA 环境
          </label>
        </div>
        <label className="mt-4 block text-sm">
          备注
          <textarea rows={3} className={fieldClass} value={form.notes} onChange={(e) => field("notes", e.target.value)} />
        </label>
        <label className="mt-4 block text-sm">
          连接方式
          <textarea
            rows={3}
            className={fieldClass}
            value={form.how_to_connect}
            onChange={(e) => field("how_to_connect", e.target.value)}
          />
        </label>
        <div className="mt-4 flex flex-wrap gap-6 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={form.bookable}
              onChange={(e) => field("bookable", e.target.checked)}
            />
            开放预约
          </label>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              disabled={!form.bookable}
              checked={form.auto_approve}
              onChange={(e) => field("auto_approve", e.target.checked)}
            />
            自动通过预约
          </label>
          {machineId ? (
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.is_active}
                disabled={lockedByAdmin}
                onChange={(e) => field("is_active", e.target.checked)}
              />
              上架
              {lockedByAdmin ? <span className="text-muted">（管理员下架了这台机器，要重新上架请提交工单）</span> : null}
            </label>
          ) : null}
        </div>
      </section>

      <section className="border border-line bg-surface p-5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-medium">可预约时段</h2>
          <button
            type="button"
            className={btnGhost}
            onClick={() => field("windows", [...form.windows, { ...emptyWindow }])}
          >
            添加
          </button>
        </div>
        <div className="mt-4 space-y-2">
          {form.windows.length === 0 ? <p className="text-sm text-muted">还没有可预约时段</p> : null}
          {form.windows.map((window, index) => (
            <div key={`${window.weekday}-${index}`} className="grid grid-cols-2 gap-2 sm:grid-cols-[1fr_1fr_1fr_1fr_auto]">
              <select
                className={fieldClass}
                value={window.repeat}
                onChange={(e) => {
                  const next = [...form.windows];
                  next[index] = { ...window, repeat: e.target.value as "weekly" | "daily" };
                  field("windows", next);
                }}
              >
                <option value="weekly">每周</option>
                <option value="daily">每日</option>
              </select>
              {window.repeat === "weekly" ? (
                <select
                  className={fieldClass}
                  value={window.weekday}
                  onChange={(e) => {
                    const next = [...form.windows];
                    next[index] = { ...window, weekday: Number(e.target.value) };
                    field("windows", next);
                  }}
                >
                  {WEEKDAYS.map((label, weekday) => (
                    <option key={label} value={weekday}>
                      {label}
                    </option>
                  ))}
                </select>
              ) : (
                <div className="mt-1 flex items-center px-3 text-sm text-muted">每日</div>
              )}
              <input
                type="time"
                className={fieldClass}
                value={window.start_time}
                onChange={(e) => {
                  const next = [...form.windows];
                  next[index] = { ...window, start_time: e.target.value };
                  field("windows", next);
                }}
              />
              <input
                type="time"
                className={fieldClass}
                value={window.end_time}
                onChange={(e) => {
                  const next = [...form.windows];
                  next[index] = { ...window, end_time: e.target.value };
                  field("windows", next);
                }}
              />
              <button
                type="button"
                className="col-span-2 justify-self-end px-2 text-sm whitespace-nowrap text-muted hover:text-danger sm:col-span-1"
                onClick={() => field("windows", form.windows.filter((_, i) => i !== index))}
              >
                删除
              </button>
            </div>
          ))}
        </div>
      </section>

      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {ok ? <p className="text-sm">{ok}</p> : null}
      <button disabled={saving} className={btnPrimary}>
        {saving ? "保存中" : machineId ? "保存" : "上架"}
      </button>
    </form>
  );
}
