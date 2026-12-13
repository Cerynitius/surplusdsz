"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

type Theme = "auto" | "light" | "dark";
const NEXT: Record<Theme, Theme> = { auto: "light", light: "dark", dark: "auto" };
const LABEL: Record<Theme, string> = { auto: "跟随系统", light: "亮色", dark: "暗色" };

/** Cycles 跟随系统 → 亮色 → 暗色. The choice lives in localStorage; layout.tsx applies it before paint. */
export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>("auto");
  useEffect(() => {
    const t = document.documentElement.dataset.theme;
    setTheme(t === "light" || t === "dark" ? t : "auto");
  }, []);
  function next() {
    const t = NEXT[theme];
    setTheme(t);
    document.documentElement.dataset.theme = t;
    try {
      if (t === "auto") localStorage.removeItem("theme");
      else localStorage.setItem("theme", t);
    } catch {}
  }
  const Icon = theme === "dark" ? Moon : theme === "light" ? Sun : Monitor;
  return (
    <button type="button" onClick={next} className="flex items-center gap-1 text-muted hover:text-ink"
      title={`外观：${LABEL[theme]}（点击切换）`} aria-label={`外观：${LABEL[theme]}`}>
      <Icon size={16} />
      <span className="hidden sm:inline">{LABEL[theme]}</span>
    </button>
  );
}
