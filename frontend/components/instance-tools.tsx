"use client";

import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { btnGhost, btnPrimary, cn, fieldClass, inlineField } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import type { Instance, UserImage } from "@/lib/types";

/** Scheduled shutdown (running instances): once, after N hours or at a time. */
export function StopAtControl({ inst, onSaved }: { inst: Instance; onSaved: () => void }) {
  const [hours, setHours] = useState("2");
  const [at, setAt] = useState("");
  const [mode, setMode] = useState<"hours" | "at">("hours");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(stopAt: string | null) {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/v1/instances/${inst.id}/stop-at`, { method: "PUT", body: JSON.stringify({ stop_at: stopAt }) });
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submit() {
    if (mode === "hours") {
      const h = Number(hours);
      if (!(h > 0)) return setError("填一个大于 0 的小时数");
      void save(new Date(Date.now() + h * 3600_000).toISOString());
    } else {
      if (!at) return setError("选一个时间");
      void save(new Date(at).toISOString());
    }
  }

  return (
    <div className="text-sm">
      {inst.stop_at ? (
        <div className="flex flex-wrap items-center gap-3">
          <span>
            将在 <b>{formatDateTime(new Date(inst.stop_at))}</b> 自动关机
          </span>
          <button className="text-accent" disabled={busy} onClick={() => save(null)}>
            取消定时关机
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span>定时关机：</span>
          <select className={inlineField} value={mode} onChange={(e) => setMode(e.target.value as "hours" | "at")}>
            <option value="hours">多少小时后</option>
            <option value="at">指定时间</option>
          </select>
          {mode === "hours" ? (
            <input className={inlineField.replace("w-auto", "w-24")} type="number" min="0.1" step="0.5" value={hours} onChange={(e) => setHours(e.target.value)} />
          ) : (
            <input className={inlineField} type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
          )}
          <button className={btnGhost} disabled={busy} onClick={submit}>
            设定
          </button>
        </div>
      )}
      {error ? <p className="mt-2 text-danger">{error}</p> : null}
    </div>
  );
}

/** Save a stopped instance's system disk as one of "my images". */
export function SaveImage({ inst, onSaved }: { inst: Instance; onSaved: () => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState(inst.name);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<UserImage | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const img = await api<UserImage>(`/api/v1/instances/${inst.id}/images`, {
        method: "POST",
        body: JSON.stringify({ name: name.trim(), note: note.trim() || null }),
      });
      setSaved(img);
      setOpen(false);
      onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (saved)
    return (
      <p className="text-sm">
        镜像「{saved.name}」正在保存（几分钟，取决于系统盘大小），这段时间不能开机。进度见{" "}
        <Link href="/me/images" className="text-accent">
          我的镜像
        </Link>
        。
      </p>
    );
  if (!open)
    return (
      <button className={btnGhost} onClick={() => setOpen(true)}>
        保存镜像
      </button>
    );
  return (
    <div className="space-y-3 text-sm">
      <p className="text-muted">把系统盘（装好的环境、/root 下除 /root/data 外的文件）存成镜像，以后在这台机器上新建实例时可以选它。数据盘 /root/data 不包含在内。</p>
      <label className="block">
        镜像名称
        <input className={fieldClass} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="block">
        备注（可选）
        <input className={fieldClass} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} placeholder="比如：torch 2.14 + vllm，已下好模型" />
      </label>
      {error ? <p className="text-danger">{error}</p> : null}
      <div className="flex gap-2">
        <button className={btnPrimary} disabled={busy || !name.trim()} onClick={save}>
          {busy ? "提交中" : "保存"}
        </button>
        <button className={btnGhost} onClick={() => setOpen(false)}>
          取消
        </button>
      </div>
    </div>
  );
}
