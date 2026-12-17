import { redirect } from "next/navigation";
import ApplicationTable from "@/components/ApplicationTable";
import FilterBar from "@/components/FilterBar";
import Pagination from "@/components/Pagination";
import KpiCard from "@/components/KpiCard";
import {
  getApplications,
  getFacetCounts,
  recordFeedback,
  updateApplicationStatus,
} from "@/lib/db";
import { ApplicationFilters } from "@/lib/types";

export const dynamic = "force-dynamic";

const PER_PAGE = 50;

export default async function HomePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;

  const status = params.status as string | undefined;
  const variant = params.variant as string | undefined;
  const company = params.company as string | undefined;
  const platform = params.platform as string | undefined;
  const page = Math.max(1, Number(params.page) || 1);

  const filters: ApplicationFilters = {
    statuses: status ? [status] : undefined,
    variants: variant ? [variant] : undefined,
    companies: company ? [company] : undefined,
    platforms: platform ? [platform] : undefined,
    limit: PER_PAGE,
    page,
  };

  const [applications, facets] = await Promise.all([
    getApplications(filters),
    getFacetCounts(filters),
  ]);

  // Derive stats from facets.statuses (same data, one fewer query)
  const stats = facets.statuses;
  const total = Object.values(stats).reduce((a, b) => a + b, 0);
  const totalPages = Math.max(1, Math.ceil(facets.total / PER_PAGE));
  const startIdx = (page - 1) * PER_PAGE;

  // Rebuild current query string for redirect after status update
  const currentQs = new URLSearchParams();
  if (status) currentQs.set("status", status);
  if (variant) currentQs.set("variant", variant);
  if (company) currentQs.set("company", company);
  if (platform) currentQs.set("platform", platform);
  if (page > 1) currentQs.set("page", String(page));
  const redirectPath = currentQs.toString() ? `/all?${currentQs}` : "/all";

  async function handleStatusUpdate(formData: FormData) {
    "use server";
    const appId = Number(formData.get("appId"));
    const newStatus = formData.get("status") as string;
    const returnTo = formData.get("returnTo") as string;
    if (appId && newStatus) {
      await updateApplicationStatus(appId, newStatus);
      if (newStatus === "interested" || newStatus === "not_interested") {
        await recordFeedback(appId, newStatus);
      }
    }
    redirect(returnTo || "/all");
  }

  return (
    <div className="space-y-5">
      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
        <KpiCard label="Total" value={total} delay="delay-100" />
        <KpiCard label="New" value={stats.new ?? 0} delay="delay-100" />
        <KpiCard label="Interested" value={stats.interested ?? 0} delay="delay-200" />
        <KpiCard label="Not Interested" value={stats.not_interested ?? 0} delay="delay-200" />
        <KpiCard label="Applied" value={stats.applied ?? 0} delay="delay-300" />
        <KpiCard label="Interviews" value={stats.interview ?? 0} delay="delay-300" />
        <KpiCard label="Offers" value={stats.offer ?? 0} delay="delay-400" />
      </div>

      {/* Filters */}
      <div className="animate-fadeInUp rounded-xl bg-white p-4 shadow-sm border border-gray-100">
        <FilterBar facets={facets} />
      </div>

      {/* Table */}
      <div className="animate-fadeInUp delay-100">
        <p className="mb-3 text-sm text-gray-500">
          {facets.total} job{facets.total !== 1 && "s"}
          {" "}&middot; page {page} of {totalPages}
        </p>
        <ApplicationTable
          applications={applications}
          startIndex={startIdx}
          showActions
          statusAction={handleStatusUpdate}
          returnTo={redirectPath}
        />
        <Pagination currentPage={page} totalPages={totalPages} />
      </div>
    </div>
  );
}
