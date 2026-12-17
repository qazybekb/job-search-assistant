import { headers } from "next/headers";
import NavBar from "@/components/NavBar";
import { isLocalWithoutLogin } from "@/lib/session";

export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const showLogout = !isLocalWithoutLogin((await headers()).get("host"));
  return (
    <>
      <NavBar showLogout={showLogout} />
      <main className="mx-auto px-4 py-6 sm:px-6">{children}</main>
    </>
  );
}
