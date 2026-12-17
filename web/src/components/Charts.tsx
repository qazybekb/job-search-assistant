"use client";

import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from "recharts";

const NAVY = "#003262";
const GOLD = "#FDB515";
const COLORS = [NAVY, GOLD, "#004080", "#E5A200", "#6B7280", "#10B981"];

interface ChartCardProps {
  title: string;
  children: React.ReactNode;
  delay?: string;
}

function ChartCard({ title, children, delay }: ChartCardProps) {
  return (
    <div
      className={`animate-fadeInUp rounded-xl bg-white p-5 shadow-sm border border-gray-100 ${delay ?? ""}`}
    >
      <h3 className="mb-4 text-sm font-semibold text-navy">{title}</h3>
      <div className="h-64">{children}</div>
    </div>
  );
}

export function DailyApplicationsChart({
  data,
}: {
  data: { date: string; count: number }[];
}) {
  return (
    <ChartCard title="Applications per Day" delay="delay-100">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data}>
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis
            dataKey="date"
            tick={{ fontSize: 11 }}
            tickFormatter={(v) => new Date(v).toLocaleDateString("en-US", { month: "short", day: "numeric" })}
          />
          <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
          <Tooltip />
          <Bar dataKey="count" fill={NAVY} radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </ChartCard>
  );
}

export function VariantBreakdownChart({
  data,
}: {
  data: { variant: string; count: number }[];
}) {
  return (
    <ChartCard title="Applications by Variant" delay="delay-300">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical">
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis type="number" tick={{ fontSize: 11 }} allowDecimals={false} />
          <YAxis
            dataKey="variant"
            type="category"
            tick={{ fontSize: 10 }}
            width={110}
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
    </ChartCard>
  );
}

export function StatusBreakdownChart({
  data,
}: {
  data: { status: string; count: number }[];
}) {
  return (
    <ChartCard title="Status Breakdown" delay="delay-400">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical">
          <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
          <XAxis type="number" tick={{ fontSize: 11 }} allowDecimals={false} />
          <YAxis
            dataKey="status"
            type="category"
            tick={{ fontSize: 10 }}
            width={110}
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
    </ChartCard>
  );
}
