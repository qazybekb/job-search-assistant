"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const links = [
  { href: "/", label: "Apply" },
  { href: "/all", label: "All Jobs" },
  { href: "/analytics", label: "Analytics" },
  { href: "/runs", label: "Pipeline Runs" },
];

export default function NavBar({ showLogout }: { showLogout: boolean }) {
  const pathname = usePathname();

  return (
    <nav className="sticky top-0 z-50 bg-navy shadow-lg">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6">
        <Link href="/" className="text-lg font-bold text-white">
          Job Tracker
        </Link>
        <div className="flex items-center gap-1">
          {links.map((link) => {
            const active =
              link.href === "/"
                ? pathname === "/"
                : pathname.startsWith(link.href);
            return (
              <Link
                key={link.href}
                href={link.href}
                className={`rounded-md px-3 py-2 text-sm font-medium transition-colors ${
                  active
                    ? "bg-navy-light text-gold"
                    : "text-gray-300 hover:bg-navy-light hover:text-white"
                }`}
              >
                {link.label}
              </Link>
            );
          })}
          {showLogout && (
            <form action="/logout" method="POST">
              <button
                type="submit"
                className="ml-4 rounded-md px-3 py-2 text-sm font-medium text-gray-400 hover:text-white"
              >
                Logout
              </button>
            </form>
          )}
        </div>
      </div>
    </nav>
  );
}
