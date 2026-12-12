"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { btnPrimary, fieldClass } from "@/lib/cn";
import type { CreditTxn } from "@/lib/types";

export default function AdminCreditsPage() {
  const [email, setEmail] = useState("");
  const [amount, setAmount] = useState("100");
  const [detail, setDetail] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const t = await api<CreditTxn>("/api/v1/credits/grant", {
        method: "POST",
        body: JSON.stringify({ email: email.trim(), amount: Number(amount), detail: detail.trim() || null }),
      });
      setMsg(`已${t.amount >= 0 ? "发放" : "扣除"} ${Math.abs(t.amount)}，对方余额 ${t.balance_after.toFixed(2)}`);
    } catch (err) {
      setMsg((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-lg">
      <h1 className="text-xl font-semibold">发积分</h1>
      <form className="mt-6 space-y-4 border border-line bg-white p-6" onSubmit={submit}>
        <label className="block text-sm">
          成员登录邮箱
          <input className={fieldClass} value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label className="block text-sm">
          数量（负数为扣除）
          <input className={fieldClass} type="number" step="any" value={amount} onChange={(e) => setAmount(e.target.value)} required />
        </label>
        <label className="block text-sm">
          说明
          <input className={fieldClass} value={detail} maxLength={200} onChange={(e) => setDetail(e.target.value)} />
        </label>
        <button className={btnPrimary} disabled={busy}>
          确定
        </button>
        {msg ? <p className="text-sm">{msg}</p> : null}
      </form>
    </div>
  );
}
