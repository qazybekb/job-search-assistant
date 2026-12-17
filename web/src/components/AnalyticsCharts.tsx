"use client";

import {
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
  Cell,
} from "recharts";

const NAVY = "#003262";
const GOLD = "#FDB515";
const GREEN = "#10B981";
const COLORS = [NAVY, GOLD, "#004080", "#E5A200", "#6B7280", GREEN];

// ---------------------------------------------------------------------------
// Score Band Chart
// ---------------------------------------------------------------------------

interface ScoreBandData {
  band: string;
  total: number;
  applied: number;
  interview: number;
}

export function ScoreBandChart({ data }: { data: ScoreBandData[] }) {
  return (
    <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 delay-200">
      <h3 className="mb-4 text-sm font-semibold text-navy">
        Score Band Analysis
      </h3>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis dataKey="band" tick={{ fontSize: 11 }} />
            <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
            <Tooltip />
            <Legend />
            <Bar dataKey="total" fill={NAVY} name="Total" radius={[4, 4, 0, 0]} />
            <Bar dataKey="applied" fill={GOLD} name="Applied" radius={[4, 4, 0, 0]} />
            <Bar dataKey="interview" fill={GREEN} name="Interview" radius={[4, 4, 0, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Skill Gap Chart (horizontal bar)
// ---------------------------------------------------------------------------

interface SkillGapData {
  skill: string;
  count: number;
}

export function SkillGapChart({ data }: { data: SkillGapData[] }) {
  return (
    <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 delay-500">
      <h3 className="mb-4 text-sm font-semibold text-navy">
        Top Missing Skills
      </h3>
      <div className="h-96">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical">
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis type="number" tick={{ fontSize: 11 }} allowDecimals={false} />
            <YAxis
              dataKey="skill"
              type="category"
              tick={{ fontSize: 10 }}
              width={120}
              tickFormatter={(v) => v.replace(/_/g, " ")}
            />
            <Tooltip />
            <Bar dataKey="count" radius={[0, 4, 4, 0]}>
              {data.map((_, i) => (
                <Cell key={i} fill={COLORS[i % COLORS.length]} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Variant Performance Table
// ---------------------------------------------------------------------------

interface VariantRow {
  variant: string;
  total: number;
  applied: number;
  interview: number;
  offer: number;
  apply_rate: number;
  interview_rate: number;
  avg_score: number | null;
}

export function VariantPerformanceTable({ data }: { data: VariantRow[] }) {
  return (
    <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 delay-300">
      <h3 className="mb-4 text-sm font-semibold text-navy">
        Variant Performance
      </h3>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-gray-200 text-left text-xs text-gray-500">
              <th className="pb-2 pr-4">Variant</th>
              <th className="pb-2 pr-4 text-right">Total</th>
              <th className="pb-2 pr-4 text-right">Applied</th>
              <th className="pb-2 pr-4 text-right">Interview</th>
              <th className="pb-2 pr-4 text-right">Offer</th>
              <th className="pb-2 pr-4 text-right">Apply Rate</th>
              <th className="pb-2 pr-4 text-right">Interview Rate</th>
              <th className="pb-2 text-right">Avg Score</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.variant} className="border-b border-gray-50 hover:bg-gray-50">
                <td className="py-2 pr-4 font-medium">
                  {row.variant.replace(/_/g, " ")}
                </td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.total}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.applied}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.interview}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.offer}</td>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {(row.apply_rate * 100).toFixed(1)}%
                </td>
                <td className="py-2 pr-4 text-right tabular-nums">
                  {(row.interview_rate * 100).toFixed(1)}%
                </td>
                <td className="py-2 text-right tabular-nums">
                  {row.avg_score != null ? row.avg_score.toFixed(2) : "-"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// ATS Performance Table
// ---------------------------------------------------------------------------

interface AtsRow {
  platform: string;
  total: number;
  applied: number;
  success_rate: number;
  interview: number;
}

export function AtsPerformanceTable({ data }: { data: AtsRow[] }) {
  return (
    <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 delay-400">
      <h3 className="mb-4 text-sm font-semibold text-navy">
        ATS Performance
      </h3>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-gray-200 text-left text-xs text-gray-500">
              <th className="pb-2 pr-4">Platform</th>
              <th className="pb-2 pr-4 text-right">Total</th>
              <th className="pb-2 pr-4 text-right">Applied</th>
              <th className="pb-2 pr-4 text-right">Interview</th>
              <th className="pb-2 text-right">Success Rate</th>
            </tr>
          </thead>
          <tbody>
            {data.map((row) => (
              <tr key={row.platform} className="border-b border-gray-50 hover:bg-gray-50">
                <td className="py-2 pr-4 font-medium">{row.platform}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.total}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.applied}</td>
                <td className="py-2 pr-4 text-right tabular-nums">{row.interview}</td>
                <td className="py-2 text-right tabular-nums">
                  {(row.success_rate * 100).toFixed(1)}%
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Conversion Trend Chart (30-day line chart)
// ---------------------------------------------------------------------------

interface ConversionTrendData {
  date: string;
  applied: number;
  interview: number;
  offer: number;
}

export function ConversionTrendChart({
  data,
}: {
  data: ConversionTrendData[];
}) {
  return (
    <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 delay-100">
      <h3 className="mb-4 text-sm font-semibold text-navy">
        Conversion Trend (30 days)
      </h3>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis
              dataKey="date"
              tick={{ fontSize: 10 }}
              tickFormatter={(v) => v.slice(5)}
            />
            <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
            <Tooltip />
            <Legend />
            <Line
              type="monotone"
              dataKey="applied"
              stroke={NAVY}
              name="Applied"
              strokeWidth={2}
              dot={false}
            />
            <Line
              type="monotone"
              dataKey="interview"
              stroke={GOLD}
              name="Interview"
              strokeWidth={2}
              dot={false}
            />
            <Line
              type="monotone"
              dataKey="offer"
              stroke={GREEN}
              name="Offer"
              strokeWidth={2}
              dot={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Weekly Metrics Chart (12-week line chart)
// ---------------------------------------------------------------------------

interface WeeklyMetricsData {
  week: string;
  total: number;
  applied: number;
  apply_rate: number;
  avg_score: number | null;
}

export function WeeklyTrendChart({ data }: { data: WeeklyMetricsData[] }) {
  const chartData = data.map((d) => ({
    ...d,
    apply_rate_pct: +(d.apply_rate * 100).toFixed(1),
    avg_score_pct: d.avg_score != null ? +(d.avg_score * 100).toFixed(1) : null,
  }));

  return (
    <div className="animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 delay-150">
      <h3 className="mb-4 text-sm font-semibold text-navy">
        Weekly Metrics (12 weeks)
      </h3>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis
              dataKey="week"
              tick={{ fontSize: 10 }}
              tickFormatter={(v) => v.slice(5)}
            />
            <YAxis
              tick={{ fontSize: 11 }}
              domain={[0, 100]}
              tickFormatter={(v) => `${v}%`}
            />
            <Tooltip
              formatter={(v: number, name: string) =>
                [`${v}%`, name]
              }
            />
            <Legend />
            <Line
              type="monotone"
              dataKey="apply_rate_pct"
              stroke={NAVY}
              name="Apply Rate %"
              strokeWidth={2}
              dot={{ r: 3 }}
            />
            <Line
              type="monotone"
              dataKey="avg_score_pct"
              stroke={GOLD}
              name="Avg Score %"
              strokeWidth={2}
              dot={{ r: 3 }}
              connectNulls
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
