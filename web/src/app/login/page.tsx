import { redirect } from "next/navigation";
import { verifyPassword, setAuthCookie } from "@/lib/auth";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const params = await searchParams;

  async function login(formData: FormData) {
    "use server";
    const password = String(formData.get("password") ?? "");
    if (!verifyPassword(password)) {
      redirect("/login?error=1");
    }
    await setAuthCookie();
    redirect("/");
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gray-50">
      <div className="animate-fadeInUp w-full max-w-sm rounded-xl bg-white p-8 shadow-lg border border-gray-100">
        <div className="mb-6 text-center">
          <h1 className="text-2xl font-bold text-navy">Auto-Apply Tracker</h1>
          <p className="mt-1 text-sm text-gray-500">
            Enter password to continue
          </p>
        </div>

        <form action={login} className="space-y-4">
          <input
            type="password"
            name="password"
            placeholder="Password"
            required
            autoFocus
            className="w-full rounded-lg border border-gray-300 px-4 py-2.5 text-sm focus:border-navy focus:outline-none focus:ring-2 focus:ring-navy/20"
          />
          {params.error && (
            <p className="text-sm text-red-600">Incorrect password</p>
          )}
          <button
            type="submit"
            className="w-full rounded-lg bg-navy py-2.5 text-sm font-medium text-white hover:bg-navy-dark transition-colors"
          >
            Sign In
          </button>
        </form>
      </div>
    </div>
  );
}
