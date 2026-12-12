"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { Booking } from "@/lib/types";

const LINKS = [
  { href: "/", label: "主页", match: (path: string) => path === "/" },
  { href: "/announcements", label: "公告", match: (path: string) => path.startsWith("/announcements") },
  { href: "/me", label: "资料", match: (path: string) => path === "/me" || path.startsWith("/people/") },
  { href: "/me/inbox", label: "审批", match: (path: string) => path === "/me/inbox" },
  { href: "/me/bookings", label: "预约", match: (path: string) => path === "/me/bookings" },
  { href: "/me/machines", label: "机器", match: (path: string) => path.startsWith("/me/machines") },
  { href: "/instances", label: "实例", match: (path: string) => path.startsWith("/instances") },
  { href: "/me/images", label: "镜像", match: (path: string) => path === "/me/images" },
  { href: "/me/credits", label: "积分", match: (path: string) => path === "/me/credits" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const isPublic = pathname === "/login" || pathname === "/register";
  const [pending, setPending] = useState(0);

  useEffect(() => {
    if (!user) return;
    api<Booking[]>("/api/v1/bookings?as=host")
      .then((rows) => setPending(rows.filter((row) => row.status === "pending").length))
      .catch(() => setPending(0));
  }, [user, pathname]);

  if (loading) {
    return <div className="grid min-h-screen place-items-center text-muted">加载中</div>;
  }

  if (isPublic) {
    return <div className="min-h-screen">{children}</div>;
  }

  if (!user) return null;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-line bg-white">
        <div className="mx-auto flex h-14 max-w-6xl items-stretch gap-8 px-6">
          <Link href="/" className="flex items-center font-semibold tracking-tight">
            surplusdsz
          </Link>
          <nav className="flex min-w-0 flex-1 items-stretch text-sm">
            {LINKS.map((link) => {
              const active = link.match(pathname);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  className={cn(
                    "flex items-center px-3 whitespace-nowrap",
                    active ? "border-b-2 border-accent text-accent" : "text-muted hover:text-ink",
                  )}
                >
                  {link.label}
                  {link.href === "/me/inbox" && pending > 0 ? (
                    <span className="ml-1.5 bg-accent px-1.5 text-[11px] leading-5 text-white">
                      {pending}
                    </span>
                  ) : null}
                </Link>
              );
            })}
            {user.is_admin ? (
              <>
                <Link
                  href="/admin/announcements"
                  className={cn(
                    "flex items-center px-3 whitespace-nowrap",
                    pathname.startsWith("/admin/announcements")
                      ? "border-b-2 border-accent text-accent"
                      : "text-muted hover:text-ink",
                  )}
                >
                  公告管理
                </Link>
                <Link
                  href="/admin/invites"
                  className={cn(
                    "flex items-center px-3 whitespace-nowrap",
                    pathname.startsWith("/admin/invites")
                      ? "border-b-2 border-accent text-accent"
                      : "text-muted hover:text-ink",
                  )}
                >
                  邀请码
                </Link>
                <Link
                  href="/admin/credits"
                  className={cn(
                    "flex items-center px-3 whitespace-nowrap",
                    pathname.startsWith("/admin/credits")
                      ? "border-b-2 border-accent text-accent"
                      : "text-muted hover:text-ink",
                  )}
                >
                  发积分
                </Link>
              </>
            ) : null}
          </nav>
          <div className="flex items-center gap-4 text-sm">
            <Link href="/me" className="hidden text-muted hover:text-ink sm:inline">
              {user.display_name}
            </Link>
            <button type="button" onClick={logout} className="text-muted hover:text-ink">
              退出
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
    </div>
  );
}
