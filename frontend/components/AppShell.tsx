"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ThemeToggle } from "@/components/ThemeProvider";

export function AppShell({
  children,
  leagueId,
  leagueName,
}: {
  children: React.ReactNode;
  leagueId?: string;
  leagueName?: string;
}) {
  const pathname = usePathname();
  const router = useRouter();

  const links = leagueId
    ? [
        { href: `/leagues/${leagueId}`, label: "Moves" },
        { href: `/leagues/${leagueId}/roster`, label: "Roster" },
        { href: `/leagues/${leagueId}/lineup`, label: "Lineup" },
        { href: `/leagues/${leagueId}/trades`, label: "Trades" },
        { href: `/leagues/${leagueId}/waivers`, label: "Waivers" },
        { href: `/leagues/${leagueId}/chat`, label: "Chat" },
        { href: `/leagues/${leagueId}/draft`, label: "Draft" },
        { href: `/leagues/${leagueId}/simulate`, label: "Simulate" },
      ]
    : [];

  return (
    <div className="relative min-h-screen">
      <header className="sticky top-0 z-20 border-b border-line/70 bg-surface/80 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3.5 sm:px-6">
          <div className="flex min-w-0 items-center gap-4">
            <Link
              href="/leagues"
              className="font-display text-xl font-bold tracking-tight text-ink no-underline sm:text-2xl"
            >
              Fantasy Copilot
            </Link>
            {leagueName ? (
              <span className="hidden truncate text-sm text-mist md:inline">
                / {leagueName}
              </span>
            ) : null}
          </div>
          <div className="flex items-center gap-2 sm:gap-3">
            {leagueId ? (
              <Link href="/leagues" className="btn-ghost hidden py-1.5 text-xs no-underline sm:inline-flex">
                All leagues
              </Link>
            ) : null}
            <ThemeToggle />
            <button
              className="btn-ghost py-1.5 text-xs"
              onClick={() => {
                localStorage.removeItem("access_token");
                localStorage.removeItem("refresh_token");
                router.push("/login");
              }}
            >
              Log out
            </button>
          </div>
        </div>
        {links.length ? (
          <nav className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-5 pb-3 sm:px-6">
            {links.map((l) => {
              const home = `/leagues/${leagueId}`;
              const active =
                l.href === home ? pathname === home : pathname.startsWith(l.href);
              return (
                <Link
                  key={l.href}
                  href={l.href}
                  className={`whitespace-nowrap rounded-md px-3 py-1.5 text-sm no-underline transition ${
                    active
                      ? "bg-accent text-white"
                      : "text-mist hover:bg-canvas hover:text-ink"
                  }`}
                >
                  {l.label}
                </Link>
              );
            })}
          </nav>
        ) : null}
      </header>
      <main className="relative mx-auto max-w-6xl px-5 py-8 sm:px-6 sm:py-10">{children}</main>
    </div>
  );
}
