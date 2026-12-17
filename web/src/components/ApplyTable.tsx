"use client";

import { useState, useRef, useMemo } from "react";
import type { JobToApply } from "@/lib/db";
import StatusBadge from "./StatusBadge";

// Resume names come from each person's profile, so colours are picked from
// the name: the same resume always gets the same colour.
const VARIANT_PALETTE = [
  "bg-purple-100 text-purple-800",
  "bg-blue-100 text-blue-800",
  "bg-amber-100 text-amber-800",
  "bg-emerald-100 text-emerald-800",
  "bg-rose-100 text-rose-800",
  "bg-cyan-100 text-cyan-800",
  "bg-lime-100 text-lime-800",
  "bg-orange-100 text-orange-800",
];

function variantColor(variant: string): string {
  let hash = 0;
  for (const ch of variant) hash = (hash * 31 + ch.codePointAt(0)!) >>> 0;
  return VARIANT_PALETTE[hash % VARIANT_PALETTE.length];
}

function variantBadge(variant: string) {
  return (
    <a
      href={`/api/resume/${encodeURIComponent(variant)}`}
      target="_blank"
      rel="noopener noreferrer"
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium hover:opacity-80 transition-opacity ${variantColor(variant)}`}
    >
      {variant.replace(/_/g, " ")}
    </a>
  );
}

interface Props {
  jobs: JobToApply[];
  totalJobs: number;
  totalCompanies: number;
  statusAction?: (formData: FormData) => void;
  bulkAction?: (formData: FormData) => void;
}

type SortKey = "company" | "score" | "variant" | "status" | "platform" | "found";

export default function ApplyTable({ jobs, totalJobs, totalCompanies, statusAction, bulkAction }: Props) {
  // Open on the shortlist (status "new"), best score first. Other statuses
  // are one click away in the Status pills.
  const [sortKey, setSortKey] = useState<SortKey>("score");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [filterVariant, setFilterVariant] = useState("");
  const [filterCompany, setFilterCompany] = useState("");
  const [filterPlatform, setFilterPlatform] = useState("");
  const [filterRemote, setFilterRemote] = useState<"" | "yes" | "no">("");
  const [filterStatus, setFilterStatus] = useState("new");
  const [search, setSearch] = useState("");
  const formRefs = useRef<Record<string, HTMLFormElement | null>>({});
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [bulkStatus, setBulkStatus] = useState("interested");

  function handleSort(key: SortKey) {
    if (sortKey === key) {
      setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setSortKey(key);
      setSortDir(key === "score" ? "desc" : "asc");
    }
  }

  // Compute facets from all jobs (unfiltered)
  const variantCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const job of jobs) {
      counts[job.resume_variant] = (counts[job.resume_variant] ?? 0) + 1;
    }
    return Object.entries(counts).sort(([, a], [, b]) => b - a);
  }, [jobs]);

  const sortedCompanies = useMemo(() => {
    const set = new Set(jobs.map((j) => j.company));
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [jobs]);

  const platformCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const job of jobs) {
      const p = job.platform ?? "unknown";
      counts[p] = (counts[p] ?? 0) + 1;
    }
    return Object.entries(counts).sort(([, a], [, b]) => b - a);
  }, [jobs]);

  const statusCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const job of jobs) {
      const s = job.status ?? "not applied";
      counts[s] = (counts[s] ?? 0) + 1;
    }
    return Object.entries(counts).sort(([, a], [, b]) => b - a);
  }, [jobs]);

  // Apply filters
  const filtered = useMemo(() => {
    return jobs.filter((job) => {
      if (filterVariant && job.resume_variant !== filterVariant) return false;
      if (filterCompany && job.company !== filterCompany) return false;
      if (filterPlatform && (job.platform ?? "unknown") !== filterPlatform) return false;
      if (filterRemote === "yes" && !job.is_remote) return false;
      if (filterRemote === "no" && job.is_remote) return false;
      if (filterStatus) {
        const jobStatus = job.status ?? "not applied";
        if (jobStatus !== filterStatus) return false;
      }
      if (search) {
        const q = search.toLowerCase();
        if (
          !job.company.toLowerCase().includes(q) &&
          !job.title.toLowerCase().includes(q)
        )
          return false;
      }
      return true;
    });
  }, [jobs, filterVariant, filterCompany, filterPlatform, filterRemote, filterStatus, search]);

  const filteredCompanies = new Set(filtered.map((j) => j.company));
  const hasFilters = !!(filterVariant || filterCompany || filterPlatform || filterRemote || filterStatus || search);

  // Status counts from filtered results
  const filteredStatusCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const job of filtered) {
      const s = job.status ?? "not applied";
      counts[s] = (counts[s] ?? 0) + 1;
    }
    return counts;
  }, [filtered]);

  function clearAll() {
    setFilterVariant("");
    setFilterCompany("");
    setFilterPlatform("");
    setFilterRemote("");
    setFilterStatus("");
    setSearch("");
  }

  function getSortValue(job: JobToApply, key: SortKey): string | number {
    switch (key) {
      case "company":
        return job.company.toLowerCase();
      case "score":
        return job.composite_score;
      case "variant":
        return job.resume_variant.toLowerCase();
      case "status":
        return (job.status ?? "").toLowerCase();
      case "platform":
        return (job.platform ?? "").toLowerCase();
      case "found":
        return job.scraped_at ?? "";
    }
  }

  const sorted = [...filtered].sort((a, b) => {
    const va = getSortValue(a, sortKey);
    const vb = getSortValue(b, sortKey);
    const cmp = va < vb ? -1 : va > vb ? 1 : 0;
    return sortDir === "desc" ? -cmp : cmp;
  });

  // Group by company for alternating backgrounds
  const companyOrder: string[] = [];
  const seen = new Set<string>();
  for (const job of sorted) {
    if (!seen.has(job.company)) {
      seen.add(job.company);
      companyOrder.push(job.company);
    }
  }
  const companyIndex = new Map(companyOrder.map((c, i) => [c, i]));

  const arrow = (key: SortKey) =>
    sortKey === key ? (sortDir === "desc" ? " \u2193" : " \u2191") : "";
  const thClass =
    "px-4 py-3 text-left font-semibold cursor-pointer select-none hover:text-gray-300 transition-colors";

  if (jobs.length === 0) {
    return (
      <div className="rounded-xl bg-white p-8 shadow-sm border border-gray-100 text-center space-y-2">
        <p className="font-semibold text-navy">No jobs yet.</p>
        <p className="text-sm text-gray-500">
          Run a search with <code className="rounded bg-gray-100 px-1">uv run scripts/search.py</code>.
          The jobs it finds show up here, best matches first.
        </p>
      </div>
    );
  }

  const pillClass = (active: boolean) =>
    `rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
      active ? "bg-navy text-white" : "text-gray-600 hover:bg-gray-100"
    }`;

  return (
    <div className="space-y-4">
      {/* Summary stats */}
      {(() => {
        const statusCards: { key: string; label: string; color: string }[] = [
          { key: "_total", label: "Total", color: "text-navy" },
          { key: "new", label: "New", color: "text-blue-600" },
          { key: "_not_applied", label: "Not Applied", color: "text-gray-400" },
          { key: "interested", label: "Interested", color: "text-yellow-600" },
          { key: "not_interested", label: "Not Interested", color: "text-red-500" },
          { key: "applied", label: "Applied", color: "text-green-600" },
          { key: "interview", label: "Interview", color: "text-purple-600" },
          { key: "offer", label: "Offer", color: "text-emerald-600" },
        ];
        return (
          <div className="grid gap-3 grid-cols-4 sm:grid-cols-4 lg:grid-cols-8">
            {statusCards.map((c) => {
              const count = c.key === "_total"
                ? filtered.length
                : c.key === "_not_applied"
                  ? filtered.filter((j) => !j.status || j.status === "new" || j.status === "not_interested").length
                  : (filteredStatusCounts[c.key] ?? 0);
              const isTotal = c.key === "_total";
              return (
                <div key={c.key} className="rounded-xl bg-white p-4 shadow-sm border border-gray-100 text-center">
                  <p className={`text-2xl font-bold ${c.color}`}>
                    {count}
                    {isTotal && hasFilters && (
                      <span className="text-sm font-normal text-gray-400">
                        /{totalJobs}
                      </span>
                    )}
                  </p>
                  <p className="text-xs text-gray-500">{c.label}</p>
                </div>
              );
            })}
          </div>
        );
      })()}

      {/* Filter bar */}
      <div className="rounded-xl bg-white p-4 shadow-sm border border-gray-100 space-y-3">
        {/* Variant pills */}
        <div>
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs font-semibold text-navy">Variant</span>
            {hasFilters && (
              <button
                type="button"
                onClick={clearAll}
                className="text-xs text-gray-400 hover:text-navy"
              >
                Clear all
              </button>
            )}
          </div>
          <div className="flex items-center gap-1 flex-wrap">
            <button
              type="button"
              onClick={() => setFilterVariant("")}
              className={pillClass(!filterVariant)}
            >
              All ({jobs.length})
            </button>
            {variantCounts.map(([v, count]) => {
              const active = filterVariant === v;
              const color = variantColor(v);
              return (
                <button
                  key={v}
                  type="button"
                  onClick={() => setFilterVariant(active ? "" : v)}
                  className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
                    active
                      ? "bg-navy text-white"
                      : color || "text-gray-600 hover:bg-gray-100"
                  }`}
                >
                  {v.replace(/_/g, " ")} ({count})
                </button>
              );
            })}
          </div>
        </div>

        {/* Status pills */}
        <div>
          <span className="text-xs font-semibold text-navy mb-1.5 block">Status</span>
          <div className="flex items-center gap-1 flex-wrap">
            <button
              type="button"
              onClick={() => setFilterStatus("")}
              className={pillClass(!filterStatus)}
            >
              All
            </button>
            {statusCounts.map(([s, count]) => {
              const active = filterStatus === s;
              return (
                <button
                  key={s}
                  type="button"
                  onClick={() => setFilterStatus(active ? "" : s)}
                  className={pillClass(active)}
                >
                  {s.replace(/_/g, " ")} ({count})
                </button>
              );
            })}
          </div>
        </div>

        {/* Company dropdown + Remote pills + Search */}
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <span className="text-xs font-semibold text-navy mb-1.5 block">
              Company
            </span>
            <select
              value={filterCompany}
              onChange={(e) => setFilterCompany(e.target.value)}
              className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs focus:border-navy focus:outline-none focus:ring-1 focus:ring-navy"
            >
              <option value="">All</option>
              {sortedCompanies.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </div>

          <div>
            <span className="text-xs font-semibold text-navy mb-1.5 block">
              Platform
            </span>
            <select
              value={filterPlatform}
              onChange={(e) => setFilterPlatform(e.target.value)}
              className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs focus:border-navy focus:outline-none focus:ring-1 focus:ring-navy"
            >
              <option value="">All</option>
              {platformCounts.map(([p, count]) => (
                <option key={p} value={p}>
                  {p} ({count})
                </option>
              ))}
            </select>
          </div>

          <div>
            <span className="text-xs font-semibold text-navy mb-1.5 block">
              Remote
            </span>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => setFilterRemote("")}
                className={pillClass(!filterRemote)}
              >
                All
              </button>
              <button
                type="button"
                onClick={() =>
                  setFilterRemote(filterRemote === "yes" ? "" : "yes")
                }
                className={pillClass(filterRemote === "yes")}
              >
                Yes
              </button>
              <button
                type="button"
                onClick={() =>
                  setFilterRemote(filterRemote === "no" ? "" : "no")
                }
                className={pillClass(filterRemote === "no")}
              >
                No
              </button>
            </div>
          </div>

          <div>
            <span className="text-xs font-semibold text-navy mb-1.5 block">
              Search
            </span>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Company or title..."
              className="rounded-lg border border-gray-200 px-2.5 py-1.5 text-xs focus:border-navy focus:outline-none focus:ring-1 focus:ring-navy w-48"
            />
          </div>
        </div>
      </div>

      {/* Table */}
      {filtered.length === 0 ? (
        filterStatus === "new" ? (
          <div className="rounded-xl bg-white p-8 shadow-sm border border-gray-100 text-center space-y-2">
            <p className="font-semibold text-navy">Your shortlist is empty.</p>
            <p className="text-sm text-gray-500">
              New matches are added here after each search, best first. Held jobs (for example over a
              company limit) and the ones you have marked are under the other statuses above.
            </p>
            <button type="button" onClick={() => setFilterStatus("")} className="text-sm text-navy underline">
              Show all statuses
            </button>
          </div>
        ) : (
          <p className="py-8 text-center text-gray-500">
            No jobs match the current filters.
          </p>
        )
      ) : (
      <div className="rounded-lg border border-gray-200 shadow-sm">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-navy text-white">
          <tr>
            <th className="w-8 px-2 py-3">
              <input
                type="checkbox"
                checked={sorted.length > 0 && sorted.every((j) => checked.has(`${j.job_id}-${j.resume_variant}`))}
                onChange={(e) => {
                  if (e.target.checked) {
                    setChecked(new Set(sorted.map((j) => `${j.job_id}-${j.resume_variant}`)));
                  } else {
                    setChecked(new Set());
                  }
                }}
                className="rounded border-gray-300"
              />
            </th>
            <th className="w-8 px-2 py-3">#</th>
            <th className={thClass} onClick={() => handleSort("company")}>
              Company{arrow("company")}
            </th>
            <th className="px-4 py-3 text-left font-semibold">Title</th>
            <th className={thClass} onClick={() => handleSort("variant")}>
              Variant{arrow("variant")}
            </th>
            <th className={thClass} onClick={() => handleSort("score")}>
              Score{arrow("score")}
            </th>
            <th className={thClass} onClick={() => handleSort("status")}>
              Status{arrow("status")}
            </th>
            <th className={thClass} onClick={() => handleSort("platform")}>
              Platform{arrow("platform")}
            </th>
            <th className={thClass} onClick={() => handleSort("found")}>
              Found{arrow("found")}
            </th>
            <th className="px-4 py-3 text-left font-semibold">Location</th>
            <th className="px-4 py-3 text-left font-semibold">Salary</th>
            <th className="px-4 py-3 text-left font-semibold">Remote</th>
            <th className="px-4 py-3 text-left font-semibold">Action</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {sorted.map((job, idx) => {
            const groupIdx = companyIndex.get(job.company) ?? 0;
            const rowBg = groupIdx % 2 === 0 ? "" : "bg-gray-50/60";

            return (
              <tr
                key={`${job.job_id}-${job.resume_variant}`}
                className={`hover:bg-gray-100 transition-colors ${rowBg}`}
              >
                <td className="px-2 py-3 text-center">
                  <input
                    type="checkbox"
                    checked={checked.has(`${job.job_id}-${job.resume_variant}`)}
                    onChange={(e) => {
                      const key = `${job.job_id}-${job.resume_variant}`;
                      setChecked((prev) => {
                        const next = new Set(prev);
                        if (e.target.checked) next.add(key);
                        else next.delete(key);
                        return next;
                      });
                    }}
                    className="rounded border-gray-300"
                  />
                </td>
                <td className="px-2 py-3 text-center text-xs text-gray-400">
                  {idx + 1}
                </td>
                <td className="px-4 py-3 font-medium">{job.company}</td>
                <td className="px-4 py-3 max-w-[350px]">
                  <a
                    href={job.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-navy hover:underline"
                  >
                    {job.title}
                  </a>
                  {(job.flags ?? []).map((flag) => (
                    <span
                      key={flag}
                      className="ml-2 inline-flex items-center rounded bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700"
                    >
                      {flag}
                    </span>
                  ))}
                </td>
                <td className="px-4 py-3">{variantBadge(job.resume_variant)}</td>
                <td className="px-4 py-3 text-xs tabular-nums font-medium">
                  {job.composite_score.toFixed(2)}
                </td>
                <td className="px-4 py-3">
                  {job.status ? (
                    <div>
                      <StatusBadge status={job.status} />
                      {job.status_reason && (
                        <div className="mt-1 text-[11px] text-gray-500">{job.status_reason}</div>
                      )}
                    </div>
                  ) : (
                    <span className="inline-flex items-center rounded-full bg-gray-50 px-2.5 py-0.5 text-xs font-medium text-gray-400">
                      not applied
                    </span>
                  )}
                </td>
                <td className="px-4 py-3 text-xs">{job.platform ?? "-"}</td>
                <td className="px-4 py-3 text-xs text-gray-500">
                  {job.scraped_at
                    ? new Date(job.scraped_at).toLocaleDateString("en-US")
                    : "-"}
                </td>
                <td className="px-4 py-3 text-xs text-gray-600">
                  {job.location ?? "-"}
                </td>
                <td className="px-4 py-3 text-xs text-gray-600">
                  {job.salary_range ?? "-"}
                </td>
                <td className="px-4 py-3 text-xs">
                  {job.is_remote ? (
                    <span className="text-green-600 font-medium">Yes</span>
                  ) : (
                    <span className="text-gray-400">No</span>
                  )}
                </td>
                <td className="px-4 py-3">
                  <select
                    defaultValue={job.status ?? "interested"}
                    onChange={(e) => {
                      const formKey = `${job.job_id}-${job.resume_variant}`;
                      const form = formRefs.current[formKey];
                      if (form) {
                        const statusInput = form.querySelector<HTMLInputElement>('input[name="status"]');
                        if (statusInput) statusInput.value = e.target.value;
                        form.requestSubmit();
                      }
                    }}
                    className="rounded border border-gray-300 px-2 py-1 text-xs"
                  >
                    {Array.from(
                      new Set([
                        ...(job.status ? [job.status] : []),
                        "new",
                        "interested",
                        "not_interested",
                        "applied",
                        "interview",
                        "offer",
                        "rejected",
                      ])
                    ).map((s) => (
                      <option key={s} value={s}>
                        {s.replace(/_/g, " ")}
                      </option>
                    ))}
                  </select>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {statusAction &&
        sorted.map((job) => {
          const formKey = `${job.job_id}-${job.resume_variant}`;
          return (
            <form
              key={formKey}
              ref={(el) => { formRefs.current[formKey] = el; }}
              action={statusAction}
              className="hidden"
            >
              <input type="hidden" name="jobId" value={job.job_id} />
              <input type="hidden" name="resumeVariant" value={job.resume_variant} />
              <input type="hidden" name="status" value={job.status ?? "interested"} />
            </form>
          );
        })}
    </div>
      )}

      {/* Sticky bulk action bar */}
      {checked.size > 0 && bulkAction && (
        <div className="sticky bottom-0 z-10 rounded-xl bg-white p-4 shadow-lg border border-gray-200 flex items-center gap-4">
          <span className="text-sm font-medium text-navy">
            {checked.size} selected
          </span>
          <select
            value={bulkStatus}
            onChange={(e) => setBulkStatus(e.target.value)}
            className="rounded-lg border border-gray-300 px-3 py-1.5 text-sm"
          >
            {["interested", "not_interested", "applied", "interview", "offer", "rejected"].map((s) => (
              <option key={s} value={s}>{s.replace(/_/g, " ")}</option>
            ))}
          </select>
          <form action={bulkAction}>
            <input type="hidden" name="entries" value={JSON.stringify(
              Array.from(checked).map((key) => {
                const [jobId, ...rest] = key.split("-");
                return { jobId: Number(jobId), resumeVariant: rest.join("-") };
              })
            )} />
            <input type="hidden" name="status" value={bulkStatus} />
            <button
              type="submit"
              className="rounded-lg bg-navy px-4 py-1.5 text-sm font-medium text-white hover:bg-navy/90 transition-colors"
            >
              Apply to {checked.size} selected
            </button>
          </form>
          <button
            type="button"
            onClick={() => setChecked(new Set())}
            className="text-sm text-gray-400 hover:text-gray-600"
          >
            Clear
          </button>
        </div>
      )}
    </div>
  );
}
