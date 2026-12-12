"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { credits } from "@/lib/instances";
import { formatDateTime } from "@/lib/format";
import type { CreditSummary } from "@/lib/types";

const KIND: Record<string, string> = { grant: "发放", charge: "使用", earn: "出租收入", adjust: "调整" };

export default function CreditsPage() {
  const [s, setS] = useState<CreditSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => api<CreditSummary>("/api/v1/credits/me").then(setS).catch((e) => setError(e.message));
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);

  if (!s) return <p className="text-muted">{error ?? "加载中"}</p>;
  return (
    <div className="space-y-6">
      <h1 className="text-xl font-semibold">积分</h1>
      <section className="grid gap-4 sm:grid-cols-3">
        <div className="border border-line bg-white p-5">
          <div className="text-sm text-muted">余额</div>
          <div className="mt-1 text-2xl font-semibold">{credits(s.balance)}</div>
        </div>
        <div className="border border-line bg-white p-5">
          <div className="text-sm text-muted">正在花</div>
          <div className="mt-1 text-2xl font-semibold">
            {credits(s.spend_rate, 3)} <span className="text-sm font-normal text-muted">/小时</span>
          </div>
          {s.spend_rate > 0 ? <div className="text-xs text-muted">余额还能跑约 {(s.balance / s.spend_rate).toFixed(1)} 小时</div> : null}
        </div>
        <div className="border border-line bg-white p-5">
          <div className="text-sm text-muted">你的机器正在赚</div>
          <div className="mt-1 text-2xl font-semibold">
            {credits(s.earn_rate, 3)} <span className="text-sm font-normal text-muted">/小时</span>
          </div>
        </div>
      </section>
      <section className="border border-line bg-white">
        <table className="w-full text-sm">
          <thead className="border-b border-line text-left text-muted">
            <tr>
              <th className="px-4 py-2 font-normal">时间</th>
              <th className="px-4 py-2 font-normal">类型</th>
              <th className="px-4 py-2 text-right font-normal">变动</th>
              <th className="px-4 py-2 text-right font-normal">余额</th>
              <th className="px-4 py-2 font-normal">说明</th>
            </tr>
          </thead>
          <tbody>
            {s.txns.length === 0 ? (
              <tr>
                <td className="px-4 py-3 text-muted" colSpan={5}>
                  还没有记录
                </td>
              </tr>
            ) : (
              s.txns.map((t) => (
                <tr key={t.id} className="border-b border-line last:border-b-0">
                  <td className="px-4 py-2 text-muted">{formatDateTime(t.created_at)}</td>
                  <td className="px-4 py-2">{KIND[t.kind] ?? t.kind}</td>
                  <td className={`px-4 py-2 text-right ${t.amount < 0 ? "text-danger" : ""}`}>
                    {t.amount > 0 ? "+" : ""}
                    {credits(t.amount, 3)}
                  </td>
                  <td className="px-4 py-2 text-right">{credits(t.balance_after)}</td>
                  <td className="px-4 py-2 text-muted">{t.detail}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        <p className="px-4 py-2 text-xs text-muted">按量使用每小时合并成一条记录。</p>
      </section>
    </div>
  );
}
