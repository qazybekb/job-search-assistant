import { getPipelineRuns } from "@/lib/db";

export const dynamic = "force-dynamic";

export default async function RunsPage() {
  const runs = await getPipelineRuns();

  return (
    <div className="space-y-6">
      <h1 className="animate-fadeInUp text-2xl font-bold text-navy">
        Pipeline Runs
      </h1>

      {runs.length === 0 ? (
        <div className="animate-fadeInUp rounded-xl bg-white p-8 text-center shadow-sm border border-gray-100">
          <p className="text-gray-500">No pipeline runs recorded yet.</p>
        </div>
      ) : (
        <div className="animate-fadeInUp delay-100 overflow-x-auto rounded-lg border border-gray-200 shadow-sm">
          <table className="min-w-full text-sm">
            <thead className="sticky top-0 bg-navy text-white">
              <tr>
                <th className="px-4 py-3 text-left font-semibold">Started</th>
                <th className="px-4 py-3 text-left font-semibold">Status</th>
                <th className="px-4 py-3 text-right font-semibold">Scraped</th>
                <th className="px-4 py-3 text-right font-semibold">Queued</th>
                <th className="px-4 py-3 text-right font-semibold">Matched</th>
                <th className="px-4 py-3 text-right font-semibold">Held</th>
                <th className="px-4 py-3 text-right font-semibold">Retry</th>
                <th className="px-4 py-3 text-right font-semibold">Failed</th>
                <th className="px-4 py-3 text-right font-semibold">Boards failed</th>
                <th className="px-4 py-3 text-right font-semibold">Duration</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {runs.map((run) => (
                <tr key={run.id} className="hover:bg-gray-50 transition-colors">
                  <td className="px-4 py-3 text-xs text-gray-600">
                    {new Date(run.started_at).toLocaleString("en-US")}
                  </td>
                  <td className="px-4 py-3">
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                        run.status === "completed"
                          ? "bg-green-100 text-green-800"
                          : run.status === "running"
                            ? "bg-blue-100 text-blue-800"
                            : "bg-red-100 text-red-800"
                      }`}
                    >
                      {run.status}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-right">{run.jobs_scraped}</td>
                  <td className="px-4 py-3 text-right">{run.jobs_queued}</td>
                  <td className="px-4 py-3 text-right">{run.jobs_matched}</td>
                  <td className="px-4 py-3 text-right">{run.jobs_held ?? "-"}</td>
                  <td className="px-4 py-3 text-right">{run.jobs_retry ?? "-"}</td>
                  <td className="px-4 py-3 text-right">{run.jobs_failed}</td>
                  <td className="px-4 py-3 text-right">{run.boards_failed ?? "-"}</td>
                  <td className="px-4 py-3 text-right text-xs text-gray-600">
                    {run.duration_seconds != null
                      ? `${Math.round(run.duration_seconds)}s`
                      : "-"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
