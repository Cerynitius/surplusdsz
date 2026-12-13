"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { ThemeToggle } from "@/components/theme-toggle";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { TodoSummary } from "@/lib/types";

const LINKS = [
  { href: "/", label: "主页", match: (path: string) => path === "/" },
  { href: "/announcements", label: "公告", match: (path: string) => path.startsWith("/announcements") },
  { href: "/me", label: "资料", match: (path: string) => path === "/me" || path.startsWith("/people/") },
  { href: "/me/inbox", label: "待办", match: (path: string) => path === "/me/inbox" || path.startsWith("/tickets") },
  { href: "/me/bookings", label: "预约", match: (path: string) => path === "/me/bookings" },
  { href: "/me/machines", label: "机器", match: (path: string) => path.startsWith("/me/machines") },
  { href: "/instances", label: "实例", match: (path: string) => path.startsWith("/instances") },
  { href: "/me/images", label: "镜像", match: (path: string) => path === "/me/images" },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const pathname = usePathname();
  const isPublic = pathname === "/login" || pathname === "/register";
  const [pending, setPending] = useState(0);

  useEffect(() => {
    if (!user) return;
    api<TodoSummary>("/api/v1/tickets/summary")
      .then((s) => setPending(s.todo_tickets + s.pending_bookings))
      .catch(() => setPending(0));
  }, [user, pathname]);

  // On narrow screens the nav is a horizontal strip; keep the current page's link in view.
  const navRef = useRef<HTMLElement>(null);
  useEffect(() => {
    const nav = navRef.current;
    const el = nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!nav || !el || nav.scrollWidth <= nav.clientWidth) return;
    const offset = el.getBoundingClientRect().left - nav.getBoundingClientRect().left + nav.scrollLeft;
    nav.scrollLeft = offset - (nav.clientWidth - el.offsetWidth) / 2;
  }, [pathname, user]);

  if (loading) {
    return <div className="grid min-h-screen place-items-center text-muted">加载中</div>;
  }

  if (isPublic) {
    return <div className="min-h-screen">{children}</div>;
  }

  if (!user) return null;

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-20 border-b border-line bg-surface">
        <div className="mx-auto flex max-w-6xl flex-wrap items-stretch px-4 sm:h-14 sm:flex-nowrap sm:gap-8 sm:px-6">
          <Link href="/" className="flex h-12 shrink-0 items-center gap-2 font-semibold tracking-tight sm:h-auto">
            <img src="/icon.svg" alt="" width={22} height={22} />
            surplusdsz
          </Link>
          <nav
            ref={navRef}
            className="order-last -mx-4 flex h-10 w-[calc(100%+2rem)] items-stretch overflow-x-auto border-t border-line px-1 text-sm [scrollbar-width:none] sm:order-none sm:mx-0 sm:h-auto sm:w-auto sm:min-w-0 sm:flex-1 sm:border-t-0 sm:px-0"
          >
            {LINKS.map((link) => {
              const active = link.match(pathname);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex shrink-0 items-center px-3 whitespace-nowrap",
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
              <Link
                href="/admin/users"
                aria-current={pathname.startsWith("/admin") ? "page" : undefined}
                className={cn(
                  "flex shrink-0 items-center px-3 whitespace-nowrap",
                  pathname.startsWith("/admin") ? "border-b-2 border-accent text-accent" : "text-muted hover:text-ink",
                )}
              >
                管理
              </Link>
            ) : null}
          </nav>
          <div className="ml-auto flex shrink-0 items-center gap-4 text-sm sm:ml-0">
            <ThemeToggle />
            <Link href="/me" className="hidden text-muted hover:text-ink sm:inline">
              {user.display_name}
            </Link>
            <button type="button" onClick={logout} className="text-muted hover:text-ink">
              退出
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">{children}</main>
    </div>
  );
}
