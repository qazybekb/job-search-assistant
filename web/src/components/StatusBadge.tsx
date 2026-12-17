const statusColors: Record<string, string> = {
  new: "bg-blue-100 text-blue-800",
  held: "bg-orange-50 text-orange-700",
  applying: "bg-sky-100 text-sky-800",
  needs_you: "bg-red-100 text-red-700",
  apply_failed: "bg-red-50 text-red-600",
  interested: "bg-yellow-100 text-yellow-800",
  not_interested: "bg-gray-100 text-gray-500",
  applied: "bg-green-100 text-green-800",
  interview: "bg-purple-100 text-purple-800",
  offer: "bg-emerald-100 text-emerald-800",
  rejected: "bg-gray-100 text-gray-600",
  withdrawn: "bg-gray-100 text-gray-400",
  no_response: "bg-gray-100 text-gray-500",
};

export default function StatusBadge({ status }: { status: string }) {
  const colors = statusColors[status] ?? "bg-gray-100 text-gray-600";
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${colors}`}
    >
      {status.replace(/_/g, " ")}
    </span>
  );
}
