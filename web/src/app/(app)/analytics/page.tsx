import {
  getConversionFunnel,
  getFeedbackCalibrations,
  getVariantPerformance,
  getScoreBandAnalysis,
  getAtsPerformance,
  getTopMissingSkills,
  getDailyApplications,
  getConversionTimeSeries,
  getWeeklyMetrics,
} from "@/lib/db";
import KpiCard from "@/components/KpiCard";
import { DailyApplicationsChart } from "@/components/Charts";
import {
  ScoreBandChart,
  SkillGapChart,
  VariantPerformanceTable,
  AtsPerformanceTable,
  ConversionTrendChart,
  WeeklyTrendChart,
} from "@/components/AnalyticsCharts";

export const dynamic = "force-dynamic";

export default async function AnalyticsPage() {
  const [funnel, variants, scoreBands, ats, missingSkills, daily, conversionTrend, weeklyMetrics, calibrations] =
    await Promise.all([
      getConversionFunnel(),
      getVariantPerformance(),
      getScoreBandAnalysis(),
      getAtsPerformance(),
      getTopMissingSkills(15),
      getDailyApplications(),
      getConversionTimeSeries(30),
      getWeeklyMetrics(12),
      getFeedbackCalibrations(),
    ]);

  const applyRate =
    funnel.queued > 0
      ? ((funnel.applied / funnel.queued) * 100).toFixed(1)
      : "0";
  const interviewRate =
    funnel.applied > 0
      ? ((funnel.interview / funnel.applied) * 100).toFixed(1)
      : "0";
  const offerRate =
    funnel.interview > 0
      ? ((funnel.offer / funnel.interview) * 100).toFixed(1)
      : "0";

  return (
    <div className="space-y-6">
      <h1 className="animate-fadeInUp text-2xl font-bold text-navy">
        Conversion Analytics
      </h1>

      {/* Funnel KPIs */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 lg:grid-cols-7">
        <KpiCard label="Queued" value={funnel.queued} />
        <KpiCard label="Applied" value={funnel.applied} delay="delay-100" />
        <KpiCard label="Interview" value={funnel.interview} delay="delay-200" />
        <KpiCard label="Offer" value={funnel.offer} delay="delay-300" />
        <KpiCard
          label="Apply Rate"
          value={`${applyRate}%`}
          delay="delay-400"
        />
        <KpiCard
          label="Interview Rate"
          value={`${interviewRate}%`}
          delay="delay-500"
        />
        <KpiCard
          label="Offer Rate"
          value={`${offerRate}%`}
          delay="delay-600"
        />
      </div>

      {/* Time-series trend charts */}
      <div className="grid gap-4 md:grid-cols-2">
        <ConversionTrendChart data={conversionTrend} />
        <WeeklyTrendChart data={weeklyMetrics} />
      </div>

      {/* Charts row */}
      <div className="grid gap-4 md:grid-cols-2">
        <DailyApplicationsChart data={daily} />
        <ScoreBandChart data={scoreBands} />
      </div>

      {/* Tables */}
      <VariantPerformanceTable data={variants} />
      <AtsPerformanceTable data={ats} />

      {/* Skill Gap */}
      <SkillGapChart data={missingSkills} />

      {/* Feedback Calibrations */}
      {calibrations.length > 0 && (
        <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100">
          <h2 className="mb-4 text-lg font-semibold text-navy">
            Feedback Calibrations
          </h2>
          {(() => {
            const interested = calibrations.find((c) => c.signal === "interested");
            const notInterested = calibrations.find((c) => c.signal === "not_interested");
            const totalSignals = (interested?.count ?? 0) + (notInterested?.count ?? 0);
            const midpoint =
              interested && notInterested
                ? ((interested.avg_score + notInterested.avg_score) / 2).toFixed(4)
                : "N/A";
            const active = totalSignals >= 10;

            return (
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg bg-green-50 p-4">
                  <p className="text-sm text-gray-500">Interested signals</p>
                  <p className="text-2xl font-bold text-green-700">
                    {interested?.count ?? 0}
                  </p>
                  <p className="text-sm text-gray-500">
                    Avg score: {interested?.avg_score.toFixed(4) ?? "N/A"}
                  </p>
                </div>
                <div className="rounded-lg bg-red-50 p-4">
                  <p className="text-sm text-gray-500">Not interested signals</p>
                  <p className="text-2xl font-bold text-red-700">
                    {notInterested?.count ?? 0}
                  </p>
                  <p className="text-sm text-gray-500">
                    Avg score: {notInterested?.avg_score.toFixed(4) ?? "N/A"}
                  </p>
                </div>
                <div className="rounded-lg bg-blue-50 p-4">
                  <p className="text-sm text-gray-500">Midpoint threshold</p>
                  <p className="text-2xl font-bold text-blue-700">{midpoint}</p>
                </div>
                <div className="rounded-lg bg-gray-50 p-4">
                  <p className="text-sm text-gray-500">Calibration status</p>
                  <p className={`text-2xl font-bold ${active ? "text-green-600" : "text-amber-600"}`}>
                    {active ? "Active" : "Collecting"}
                  </p>
                  <p className="text-sm text-gray-500">
                    {totalSignals}/10 signals {active ? "(adj: \u00B10.05)" : "needed"}
                  </p>
                </div>
              </div>
            );
          })()}
        </div>
      )}
    </div>
  );
}
