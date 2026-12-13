"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/cn";

const TABS = [
  { href: "/admin/users", label: "成员" },
  { href: "/admin/tickets", label: "工单" },
  { href: "/admin/ops", label: "运维助手" },
  { href: "/admin/instances", label: "实例" },
  { href: "/admin/machines", label: "机器" },
  { href: "/admin/bookings", label: "预约" },
  { href: "/admin/images", label: "镜像" },
  { href: "/admin/invites", label: "邀请码" },
  { href: "/admin/announcements", label: "公告" },
];

/** Tabs across the admin pages; children render only for admins. */
export function AdminPage({ isAdmin, children }: { isAdmin: boolean | undefined; children: React.ReactNode }) {
  if (!isAdmin) return <p className="text-muted">无权访问</p>;
  return (
    <div className="space-y-6">
      <AdminTabs />
      {children}
    </div>
  );
}

export function AdminTabs() {
  const pathname = usePathname();
  return (
      <nav className="flex flex-wrap gap-1 border-b border-line text-sm">
        {TABS.map((t) => (
          <Link
            key={t.href}
            href={t.href}
            className={cn(
              "px-3 py-2",
              pathname.startsWith(t.href) ? "border-b-2 border-accent text-accent" : "text-muted hover:text-ink",
            )}
          >
            {t.label}
          </Link>
        ))}
      </nav>
  );
}

export const thCls = "px-3 py-2 text-left font-normal whitespace-nowrap text-muted";
export const tdCls = "px-3 py-2 align-top whitespace-nowrap";
/** For cells with free text (notes, errors) that should wrap. */
export const tdWrapCls = "min-w-48 px-3 py-2 align-top";
export const actCls = "text-accent hover:underline disabled:opacity-50";
