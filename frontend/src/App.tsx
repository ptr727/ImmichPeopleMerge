import { useEffect, useState } from "react";
import SettingsPage from "./SettingsPage";
import StatusPage from "./StatusPage";

type Page = "status" | "settings";

function pageFromHash(): Page {
  return window.location.hash === "#/settings" ? "settings" : "status";
}

const links: { page: Page; label: string; hash: string }[] = [
  { page: "status", label: "Status", hash: "#/" },
  { page: "settings", label: "Settings", hash: "#/settings" },
];

export default function App() {
  const [page, setPage] = useState<Page>(pageFromHash);

  useEffect(() => {
    const onChange = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);

  return (
    <main className="min-h-screen bg-slate-900 p-6 text-slate-100">
      <h1 className="mb-4 text-2xl font-bold">ImmichPeopleMerge {page === "settings" ? "settings" : "status"}</h1>
      <nav aria-label="Pages" className="mb-4 flex gap-2">
        {links.map((link) => {
          const current = link.page === page;
          return (
            <a
              key={link.page}
              href={link.hash}
              aria-current={current ? "page" : undefined}
              className={`rounded px-3 py-1 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400 ${
                current ? "bg-slate-700 text-white underline underline-offset-4" : "text-slate-300 hover:bg-slate-800"
              }`}
            >
              {link.label}
            </a>
          );
        })}
      </nav>
      {page === "settings" ? <SettingsPage /> : <StatusPage />}
    </main>
  );
}
