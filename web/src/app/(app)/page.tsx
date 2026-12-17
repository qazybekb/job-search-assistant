import { redirect } from "next/navigation";
import { getJobsToApply, recordFeedbackByJobId, upsertApplicationStatus } from "@/lib/db";
import ApplyTable from "@/components/ApplyTable";

export const dynamic = "force-dynamic";

export default async function ApplyPage() {
  const jobs = await getJobsToApply();

  const companies = new Set(jobs.map((j) => j.company));

  async function handleStatusUpdate(formData: FormData) {
    "use server";
    const jobId = Number(formData.get("jobId"));
    const resumeVariant = formData.get("resumeVariant") as string;
    const status = formData.get("status") as string;
    if (jobId && resumeVariant && status) {
      await upsertApplicationStatus(jobId, resumeVariant, status);
      if (status === "interested" || status === "not_interested") {
        await recordFeedbackByJobId(jobId, status);
      }
    }
    redirect("/");
  }

  async function handleBulkStatusUpdate(formData: FormData) {
    "use server";
    const entries = JSON.parse(formData.get("entries") as string) as { jobId: number; resumeVariant: string }[];
    const status = formData.get("status") as string;
    if (!entries?.length || !status) return;
    for (const { jobId, resumeVariant } of entries) {
      await upsertApplicationStatus(jobId, resumeVariant, status);
      if (status === "interested" || status === "not_interested") {
        await recordFeedbackByJobId(jobId, status);
      }
    }
    redirect("/");
  }

  return (
    <div className="space-y-6">
      <h1 className="animate-fadeInUp text-2xl font-bold text-navy">
        Jobs to Apply
      </h1>

      <div className="animate-fadeInUp delay-100">
        <ApplyTable
          jobs={jobs}
          totalJobs={jobs.length}
          totalCompanies={companies.size}
          statusAction={handleStatusUpdate}
          bulkAction={handleBulkStatusUpdate}
        />
      </div>
    </div>
  );
}
