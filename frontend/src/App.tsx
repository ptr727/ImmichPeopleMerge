import type { ReactNode } from "react";
import type { Status } from "./types";
import { useStatus } from "./useStatus";

const number = new Intl.NumberFormat("en-US");

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-lg border border-slate-700 bg-slate-800 p-4">
      <h2 className="mb-3 text-lg font-semibold">{title}</h2>
      <div className="space-y-2 text-sm">{children}</div>
    </section>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex justify-between gap-4">
      <span className="text-slate-400">{label}</span>
      <span className="text-right break-all">{children}</span>
    </div>
  );
}

function Badge({ ok, children }: { ok: boolean; children: ReactNode }) {
  const color = ok ? "bg-emerald-900 text-emerald-200" : "bg-amber-900 text-amber-200";
  return <span className={`rounded px-2 py-0.5 text-xs font-medium ${color}`}>{children}</span>;
}

function Chips({ items }: { items: string[] }) {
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

function Note({ children }: { children: ReactNode }) {
  return <p className="text-xs text-slate-400">{children}</p>;
}

function settingsMode(modes: Status["modes"]): { label: string; text: string } {
  if (modes.settings_writable) {
    return { label: "Settings read-write", text: "Immich settings can be read and changed from here." };
  }
  if (modes.settings_readable) {
    return { label: "Settings read-only", text: "Immich settings can be read but not changed." };
  }
  return { label: "Settings unavailable", text: "No admin API key with settings permission is configured." };
}

function ImmichCard({ status }: { status: Status }) {
  const { immich } = status;
  return (
    <Card title="Immich">
      <Row label="URL">{immich.url ?? "not set"}</Row>
      <Row label="Version">{immich.version ?? "unknown"}</Row>
      <Row label="Reachable">
        <Badge ok={immich.reachable}>{immich.reachable ? "yes" : "no"}</Badge>
      </Row>
      {immich.error !== null && <Note>{immich.error}</Note>}
    </Card>
  );
}

function KeyCard({ status }: { status: Status }) {
  const { key, modes } = status;
  const settings = settingsMode(modes);
  return (
    <Card title="API key">
      <Row label="Present">
        <Badge ok={key.present}>{key.present ? "yes" : "no"}</Badge>
      </Row>
      {key.permissions !== null && <Chips items={key.permissions} />}
      {key.error !== null && <Note>{key.error}</Note>}
      <Row label="Merge mode">
        <Badge ok={modes.merge_enabled}>{modes.merge_enabled ? "Merge enabled" : "Dry-run"}</Badge>
      </Row>
      <Note>
        {modes.merge_enabled
          ? "Merges are sent to Immich."
          : "Merges are only simulated: dry-run is on or the key lacks person.merge."}
      </Note>
      <Row label="Settings mode">
        <Badge ok={modes.settings_readable}>{settings.label}</Badge>
      </Row>
      <Note>{settings.text}</Note>
    </Card>
  );
}

function DatabaseCard({ status }: { status: Status }) {
  const { database } = status;
  return (
    <Card title="Database">
      <Row label="Reachable">
        <Badge ok={database.reachable}>{database.reachable ? "yes" : "no"}</Badge>
      </Row>
      <Row label="Schema check">
        <Badge ok={database.schema_ok}>{database.schema_ok ? "pass" : "fail"}</Badge>
      </Row>
      {database.missing.length > 0 && <Chips items={database.missing} />}
      {Object.entries(database.counts).map(([name, count]) => (
        <Row key={name} label={name.replaceAll("_", " ")}>
          {number.format(count)}
        </Row>
      ))}
      {database.error !== null && <Note>{database.error}</Note>}
    </Card>
  );
}

function ToolCard({ status }: { status: Status }) {
  const { tool, settings } = status;
  return (
    <Card title="Tool">
      <Row label="Version">{tool.version}</Row>
      <Row label="Config directory">{tool.config_dir}</Row>
      <Row label="Dry-run">{settings.dry_run ? "on" : "off"}</Row>
      <Row label="Distance cap">{settings.default_distance_cap}</Row>
      <Row label="Merge chunk size">{settings.merge_chunk_size}</Row>
    </Card>
  );
}

export default function App() {
  const { data, error } = useStatus();
  return (
    <main className="min-h-screen bg-slate-900 p-6 text-slate-100">
      <h1 className="mb-4 text-2xl font-bold">ImmichPeopleMerge status</h1>
      {error !== null && (
        <div role="alert" className="mb-4 rounded border border-red-700 bg-red-950 p-3 text-sm text-red-200">
          {error}
        </div>
      )}
      {data === null ? (
        error === null && <p>Loading...</p>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          <ImmichCard status={data} />
          <KeyCard status={data} />
          <DatabaseCard status={data} />
          <ToolCard status={data} />
        </div>
      )}
    </main>
  );
}
