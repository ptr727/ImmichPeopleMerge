import type { ReactNode } from "react";

export function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-700 bg-slate-800 p-4">
      <h2 className="mb-3 text-lg font-semibold">{title}</h2>
      <div className="space-y-2 text-sm">{children}</div>
    </section>
  );
}

export function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4">
      <span className="text-slate-400">{label}</span>
      <span className="text-right break-all">{children}</span>
    </div>
  );
}

export function Badge({ ok, children }: { ok: boolean; children: ReactNode }) {
  const color = ok ? "bg-emerald-900 text-emerald-200" : "bg-amber-900 text-amber-200";
  return <span className={`rounded px-2 py-0.5 text-xs font-medium ${color}`}>{children}</span>;
}

export function Chips({ items }: { items: string[] }) {
  return (
    <ul className="flex flex-wrap gap-1">
      {items.map((item) => (
        <li key={item} className="rounded bg-slate-700 px-2 py-0.5 text-xs">
          {item}
        </li>
      ))}
    </ul>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs text-slate-400">{children}</p>;
}
