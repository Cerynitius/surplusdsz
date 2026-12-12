"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { btnGhost } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import type { UserImage } from "@/lib/types";

const STATUS: Record<UserImage["status"], string> = { saving: "保存中", ready: "可用", failed: "保存失败" };

export default function MyImagesPage() {
  const [imgs, setImgs] = useState<UserImage[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(() => {
    api<UserImage[]>("/api/v1/images").then(setImgs).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 10000);
    return () => clearInterval(t);
  }, [load]);

  async function remove(img: UserImage) {
    if (!confirm(`删除镜像「${img.name}」？删除后不能恢复；已经用它建好的实例不受影响。`)) return;
    setBusy(img.id);
    setError(null);
    try {
      await api(`/api/v1/images/${img.id}`, { method: "DELETE" });
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">我的镜像</h1>
        <p className="mt-1 text-sm text-muted">
          在实例详情页关机后点「保存镜像」，把装好的环境存下来；新建实例时可以从它开始。镜像只在保存它的机器上可用，不含数据盘 /root/data。
        </p>
      </div>
      {error ? <p className="text-sm text-danger">{error}</p> : null}
      {!imgs ? (
        <p className="text-muted">加载中</p>
      ) : imgs.length === 0 ? (
        <p className="border border-line bg-white p-6 text-sm text-muted">还没有镜像。</p>
      ) : (
        <div className="overflow-x-auto border border-line bg-white">
          <table className="w-full text-sm">
            <thead className="border-b border-line text-left text-muted">
              <tr>
                <th className="px-4 py-2 font-normal">名称</th>
                <th className="px-4 py-2 font-normal">机器</th>
                <th className="px-4 py-2 font-normal">来自</th>
                <th className="px-4 py-2 font-normal">大小</th>
                <th className="px-4 py-2 font-normal">状态</th>
                <th className="px-4 py-2 font-normal">保存于</th>
                <th className="px-4 py-2" />
              </tr>
            </thead>
            <tbody>
              {imgs.map((img) => (
                <tr key={img.id} className="border-b border-line last:border-0">
                  <td className="px-4 py-2">
                    <div>{img.name}</div>
                    {img.note ? <div className="text-xs text-muted">{img.note}</div> : null}
                  </td>
                  <td className="px-4 py-2">{img.machine_name}</td>
                  <td className="px-4 py-2 text-muted">
                    {img.source_instance_id ? (
                      <Link className="text-accent" href={`/instances/${img.source_instance_id}`}>
                        {img.source_name}
                      </Link>
                    ) : (
                      img.source_name
                    )}
                    {img.base_image ? <div className="text-xs">基于 {img.base_image}</div> : null}
                  </td>
                  <td className="px-4 py-2">{img.size_gb != null ? `${img.size_gb} GB` : "—"}</td>
                  <td className="px-4 py-2">
                    <span className={img.status === "failed" ? "text-danger" : img.status === "saving" ? "text-muted" : ""}>{STATUS[img.status]}</span>
                    {img.error ? <div className="max-w-xs truncate text-xs text-danger" title={img.error}>{img.error}</div> : null}
                  </td>
                  <td className="px-4 py-2 text-muted">{formatDateTime(new Date(img.created_at))}</td>
                  <td className="whitespace-nowrap px-4 py-2 text-right">
                    {img.status === "ready" ? (
                      <Link className="mr-3 text-accent" href={`/instances/new?machine=${img.machine_id}&image=${encodeURIComponent(img.tag)}`}>
                        用它新建实例
                      </Link>
                    ) : null}
                    <button className={btnGhost} disabled={busy === img.id || img.status === "saving"} onClick={() => remove(img)}>
                      删除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
