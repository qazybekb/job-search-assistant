interface KpiCardProps {
  label: string;
  value: string | number;
  delay?: string;
}

export default function KpiCard({ label, value, delay }: KpiCardProps) {
  return (
    <div
      className={`animate-bubbleIn rounded-xl bg-white p-5 shadow-sm border border-gray-100 ${delay ?? ""}`}
    >
      <p className="text-sm font-medium text-gray-500">{label}</p>
      <p className="mt-1 text-2xl font-bold text-navy">{value}</p>
    </div>
  );
}
