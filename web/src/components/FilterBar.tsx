"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useTransition, useCallback } from "react";
import { FacetCounts } from "@/lib/types";

const STATUS_OPTIONS = [
  "new",
  "interested",
  "not_interested",
  "applied",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
  "no_response",
];

interface FilterBarProps {
  facets: FacetCounts;
}

export default function FilterBar({ facets }: FilterBarProps) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [isPending, startTransition] = useTransition();

  const pushParams = useCallback(
    (params: URLSearchParams) => {
      const qs = params.toString();
      startTransition(() => router.push(qs ? `/all?${qs}` : "/all"));
    },
    [router]
  );

  const setParam = useCallback(
    (key: string, value: string) => {
      const params = new URLSearchParams(searchParams.toString());
      if (value) params.set(key, value);
      else params.delete(key);
      params.delete("page"); // reset to page 1 on filter change
      pushParams(params);
    },
    [searchParams, pushParams]
  );

  const currentStatus = searchParams.get("status") ?? "";
  const currentVariant = searchParams.get("variant") ?? "";
  const currentCompany = searchParams.get("company") ?? "";
  const currentPlatform = searchParams.get("platform") ?? "";
  const sortedVariants = Object.entries(facets.variants).sort(([, a], [, b]) => b - a);
  const sortedCompanies = Object.entries(facets.companies).sort(([a], [b]) => a.localeCompare(b));
  const sortedPlatforms = Object.entries(facets.platforms).sort(([, a], [, b]) => b - a);

  const hasFilters =
    searchParams.has("status") ||
    searchParams.has("variant") ||
    searchParams.has("company") ||
    searchParams.has("platform");

  return (
    <div className={`space-y-3 transition-opacity duration-150 ${isPending ? "opacity-60" : ""}`}>
      {/* Status */}
      <div>
        <div className="flex items-center justify-between mb-1.5">
          <span className="text-xs font-semibold text-navy">Status</span>
          {hasFilters && (
            <button
              type="button"
              onClick={() => pushParams(new URLSearchParams())}
              className="text-xs text-gray-400 hover:text-navy"
            >
              Clear all
            </button>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setParam("status", "")}
            className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
              !currentStatus ? "bg-navy text-white" : "text-gray-600 hover:bg-gray-100"
            }`}
          >
            All ({facets.total})
          </button>
          {STATUS_OPTIONS.map((s) => {
            const count = facets.statuses[s] ?? 0;
            const active = currentStatus === s;
            return (
              <button
                key={s}
                type="button"
                onClick={() => setParam("status", active ? "" : s)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? "bg-navy text-white"
                    : count > 0
                      ? "text-gray-600 hover:bg-gray-100"
                      : "text-gray-300"
                }`}
              >
                {s.replace(/_/g, " ")} ({count})
              </button>
            );
          })}
        </div>
      </div>

      {/* Variant */}
      <div>
        <span className="text-xs font-semibold text-navy mb-1.5 block">Variant</span>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setParam("variant", "")}
            className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
              !currentVariant ? "bg-navy text-white" : "text-gray-600 hover:bg-gray-100"
            }`}
          >
            All
          </button>
          {sortedVariants.map(([v, count]) => {
            const active = currentVariant === v;
            return (
              <button
                key={v}
                type="button"
                onClick={() => setParam("variant", active ? "" : v)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  active ? "bg-navy text-white" : "text-gray-600 hover:bg-gray-100"
                }`}
              >
                {v.replace(/_/g, " ")} ({count})
              </button>
            );
          })}
        </div>
      </div>

      {/* Company + Platform */}
      <div className="flex flex-wrap items-end gap-4">
        <div>
          <span className="text-xs font-semibold text-navy mb-1.5 block">Company</span>
          <select
            value={currentCompany}
            onChange={(e) => setParam("company", e.target.value)}
            className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs focus:border-navy focus:outline-none focus:ring-1 focus:ring-navy"
          >
            <option value="">All</option>
            {sortedCompanies.map(([c, count]) => (
              <option key={c} value={c}>{c} ({count})</option>
            ))}
          </select>
        </div>
        <div>
          <span className="text-xs font-semibold text-navy mb-1.5 block">Platform</span>
          <select
            value={currentPlatform}
            onChange={(e) => setParam("platform", e.target.value)}
            className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs focus:border-navy focus:outline-none focus:ring-1 focus:ring-navy"
          >
            <option value="">All</option>
            {sortedPlatforms.map(([p, count]) => (
              <option key={p} value={p}>{p} ({count})</option>
            ))}
          </select>
        </div>
      </div>
    </div>
  );
}
