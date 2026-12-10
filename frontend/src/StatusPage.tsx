import RecentMerges from "./RecentMerges";
import type { Status } from "./types";
import { Badge, Card, Chips, Note, Row } from "./ui";
import type { StatusState } from "./useStatus";

const number = new Intl.NumberFormat("en-US");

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

function mergeMode(status: Status): { label: string; text: string } {
  const { key, modes, settings, version_check: versionCheck } = status;
  if (modes.merge_enabled) {
    return { label: "Merge enabled", text: "Merges are sent to Immich." };
  }
  // Dry run off and the key can merge, so only the version verdict stops live merging, and the server refuses rather than simulates.
  if (!settings.dry_run && !versionCheck.merge_allowed && (key.permissions ?? []).includes("person.merge")) {
    return {
      label: "Merge refused",
      text: "Merges are refused, not simulated: the Immich version is outside the tested range.",
    };
  }
  return { label: "Dry-run", text: "Merges are only simulated: dry-run is on or the key lacks person.merge." };
}

function KeyCard({ status }: { status: Status }) {
  const { key, modes } = status;
  const settings = settingsMode(modes);
  const merge = mergeMode(status);
  return (
    <Card title="API key">
      <Row label="Present">
        <Badge ok={key.present}>{key.present ? "yes" : "no"}</Badge>
      </Row>
      {key.permissions !== null && <Chips items={key.permissions} />}
      {key.error !== null && <Note>{key.error}</Note>}
      <Row label="Merge mode">
        <Badge ok={modes.merge_enabled}>{merge.label}</Badge>
      </Row>
      <Note>{merge.text}</Note>
      {!status.version_check.merge_allowed && (
        <Note>
          Immich {status.immich.version ?? "(version unreadable)"} is outside the tested range {status.version_check.tested_lowest} to{" "}
          {status.version_check.tested_highest}, so live merging is refused. Set PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true to lift this.
        </Note>
      )}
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
      {tool.settings_error !== null && <Note>{tool.settings_error}</Note>}
      <Row label="Dry-run">{settings.dry_run ? "on" : "off"}</Row>
      <Row label="Distance cap">{settings.default_distance_cap}</Row>
      <Row label="Merge chunk size">{settings.merge_chunk_size}</Row>
    </Card>
  );
}

export default function StatusPage({ data, error }: StatusState) {
  return (
    <>
      {error !== null && (
        <div role="alert" className="mb-4 rounded border border-bad-fg bg-bad-bg p-3 text-sm text-bad-fg">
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
          <RecentMerges />
        </div>
      )}
    </>
  );
}
