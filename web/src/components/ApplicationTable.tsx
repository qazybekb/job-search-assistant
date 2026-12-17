"use client";

import { Fragment, useState } from "react";
import StatusBadge from "./StatusBadge";
import CopyButton from "./CopyButton";
import type { Application } from "@/lib/db";

interface Props {
  applications: Application[];
  startIndex?: number;
  showActions?: boolean;
  statusAction?: (formData: FormData) => void;
  returnTo?: string;
}

export default function ApplicationTable({
  applications,
  startIndex = 0,
  showActions,
  statusAction,
  returnTo = "/",
}: Props) {
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  type SortKey =
    | "company"
    | "title"
    | "variant"
    | "score"
    | "confidence"
    | "jdMatch"
    | "salary"
    | "status"
    | "found"
    | "platform";
  const [sortKey, setSortKey] = useState<SortKey>("found");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");

  function handleSort(key: SortKey) {
    if (sortKey === key) {
      setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    } else {
      setSortKey(key);
      setSortDir("desc");
    }
  }

  function getSortValue(app: Application, key: SortKey): string | number {
    switch (key) {
      case "company": return app.company?.toLowerCase() ?? "";
      case "title": return app.title?.toLowerCase() ?? "";
      case "variant": return app.resume_variant?.toLowerCase() ?? "";
      case "score": return app.composite_score ?? 0;
      case "confidence": return app.classify_confidence ?? 0;
      case "jdMatch": return app.jd_resume_similarity ?? 0;
      case "salary": return app.salary_range?.toLowerCase() ?? "";
      case "status": return app.status?.toLowerCase() ?? "";
      case "found": return app.queued_at ?? "";
      case "platform": return app.platform?.toLowerCase() ?? "";
    }
  }

  const arrow = (key: SortKey) => sortKey === key ? (sortDir === "desc" ? " \u2193" : " \u2191") : "";
  const thClass = "px-4 py-3 text-left font-semibold cursor-pointer select-none hover:text-gray-300 transition-colors";

  if (applications.length === 0) {
    return (
      <p className="py-8 text-center text-gray-500">
        No jobs match the selected filters.
      </p>
    );
  }

  function toggle(id: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div className="rounded-lg border border-gray-200 shadow-sm">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-navy text-white">
          <tr>
            <th className="w-8 px-2 py-3">#</th>
            <th className={thClass} onClick={() => handleSort("company")}>Company{arrow("company")}</th>
            <th className={thClass} onClick={() => handleSort("title")}>Title{arrow("title")}</th>
            <th className={thClass} onClick={() => handleSort("variant")}>Variant{arrow("variant")}</th>
            <th className={thClass} onClick={() => handleSort("score")}>Score{arrow("score")}</th>
            <th className={thClass} onClick={() => handleSort("confidence")}>Confidence{arrow("confidence")}</th>
            <th className={thClass} onClick={() => handleSort("jdMatch")}>JD Match{arrow("jdMatch")}</th>
            <th className={thClass} onClick={() => handleSort("salary")}>Salary{arrow("salary")}</th>
            <th className={thClass} onClick={() => handleSort("status")}>Status{arrow("status")}</th>
            <th className={thClass} onClick={() => handleSort("found")}>Found{arrow("found")}</th>
            <th className={thClass} onClick={() => handleSort("platform")}>Platform{arrow("platform")}</th>
            {showActions && (
              <th className="px-4 py-3 text-left font-semibold">Action</th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {[...applications].sort((a, b) => {
            const va = getSortValue(a, sortKey);
            const vb = getSortValue(b, sortKey);
            const cmp = va < vb ? -1 : va > vb ? 1 : 0;
            return sortDir === "desc" ? -cmp : cmp;
          }).map((app, idx) => {
            const isOpen = expanded.has(app.id);
            const hasScreening = app.screening_answers && Object.keys(app.screening_answers).length > 0;
            const hasSkills = (app.skills_matched?.length ?? 0) > 0 || (app.skills_missing?.length ?? 0) > 0;
            const hasDetail = hasScreening || hasSkills;
            const screeningEntries = app.screening_answers
              ? Object.entries(app.screening_answers)
              : [];

            return (
              <Fragment key={app.id}>
                <tr className="hover:bg-gray-50 transition-colors">
                  <td className="px-2 py-3 text-center text-xs text-gray-400 cursor-pointer" onClick={() => hasDetail && toggle(app.id)}>
                    {startIndex + idx + 1}
                  </td>
                  <td className="px-4 py-3 font-medium">{app.company}</td>
                  <td className="px-4 py-3 max-w-[300px]">
                    <a
                      href={app.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-navy hover:underline"
                    >
                      {app.title}
                    </a>
                  </td>
                  <td className="px-4 py-3 text-xs">{app.resume_variant}</td>
                  <td className="px-4 py-3 text-xs tabular-nums font-medium">{(app.composite_score ?? 0).toFixed(2)}</td>
                  <td className="px-4 py-3 text-xs tabular-nums text-gray-600">{app.classify_confidence != null ? app.classify_confidence.toFixed(2) : "-"}</td>
                  <td className="px-4 py-3 text-xs tabular-nums text-gray-600">{app.jd_resume_similarity != null ? app.jd_resume_similarity.toFixed(2) : "-"}</td>
                  <td className="px-4 py-3 text-xs text-gray-600">{app.salary_range ?? "-"}</td>
                  <td className="px-4 py-3">
                    <StatusBadge status={app.status} />
                  </td>
                  <td className="px-4 py-3 text-xs text-gray-500">
                    {app.queued_at
                      ? new Date(app.queued_at).toLocaleDateString("en-US")
                      : "-"}
                  </td>
                  <td className="px-4 py-3 text-xs">{app.platform ?? "-"}</td>
                  {showActions && (
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1">
                        <input type="hidden" name="appId" value={app.id} form={`status-form-${app.id}`} />
                        <select
                          name="status"
                          defaultValue={app.status}
                          form={`status-form-${app.id}`}
                          className="rounded border border-gray-300 px-2 py-1 text-xs"
                        >
                          {[
                            "new",
                            "interested",
                            "not_interested",
                            "applied",
                            "interview",
                            "offer",
                            "rejected",
                          ].map((s) => (
                            <option key={s} value={s}>
                              {s.replace(/_/g, " ")}
                            </option>
                          ))}
                        </select>
                        <button
                          type="submit"
                          form={`status-form-${app.id}`}
                          className="rounded bg-navy px-2 py-1 text-xs text-white hover:bg-navy-dark"
                        >
                          Update
                        </button>
                      </div>
                    </td>
                  )}
                </tr>
                {isOpen && hasDetail && (
                  <tr>
                    <td colSpan={showActions ? 12 : 11} className="bg-gray-50 px-6 py-4">
                      <div className="flex flex-wrap gap-x-6 gap-y-4">
                        {hasSkills && (
                          <div className="min-w-[300px] flex-1">
                            <div className="mb-1 text-xs font-semibold text-navy">Skills</div>
                            <div className="flex flex-wrap gap-1">
                              {app.skills_matched?.map((s) => (
                                <span key={s} className="rounded-full bg-green-100 text-green-800 px-2 py-0.5 text-xs">
                                  {s.replace(/_/g, " ")}
                                </span>
                              ))}
                              {app.skills_missing?.map((s) => (
                                <span key={s} className="rounded-full bg-red-100 text-red-700 px-2 py-0.5 text-xs">
                                  {s.replace(/_/g, " ")}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}
                        {screeningEntries.length > 0 && (
                          <div className="min-w-[300px] flex-1">
                            <div className="mb-1 flex items-center gap-2 text-xs font-semibold text-navy">
                              Screening answers ({screeningEntries.length})
                              <CopyButton
                                text={screeningEntries
                                  .map(([k, v]) => `${k.replace(/_/g, " ")}: ${String(v)}`)
                                  .join("\n")}
                              />
                            </div>
                            <div className="max-h-48 overflow-auto rounded-lg bg-white p-3 text-xs text-gray-600 border border-gray-200 space-y-1.5">
                              {screeningEntries.map(([key, val]) => (
                                <div key={key}>
                                  <span className="font-medium text-gray-700">
                                    {key.replace(/_/g, " ")}:
                                  </span>{" "}
                                  {String(val)}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
      {showActions && statusAction && applications.map((app) => (
        <form key={app.id} id={`status-form-${app.id}`} action={statusAction} className="hidden">
          <input type="hidden" name="returnTo" value={returnTo} />
        </form>
      ))}
    </div>
  );
}
