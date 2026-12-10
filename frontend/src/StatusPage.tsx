import { type MergeModeInfo, mergeMode, versionSubject } from "./merge";
import RecentMerges from "./RecentMerges";
import type { Status } from "./types";
import { Badge, Card, Chips, Note, Row } from "./ui";
import type { StatusState } from "./useStatus";

const number = new Intl.NumberFormat("en-US");

function settingsMode(status: Status): { label: string; text: string } {
  const { modes, version_check: check } = status;
  const { permissions } = status.admin_key;
  const canUpdate = permissions !== null && (permissions.includes("all") || permissions.includes("adminConfig.update"));
  if (modes.settings_writable) {
    return { label: "Settings read-write", text: "Immich settings can be read and changed from here." };
  }
  if (modes.settings_readable && canUpdate && !status.settings.allow_immich_config_writes) {
    return { label: "Settings read-only", text: "Immich settings can be read, but changes are turned off in this tool's settings." };
  }
  if (modes.settings_readable && canUpdate && !check.merge_allowed) {
    return {
      label: "Settings read-only",
      text: `${versionSubject(status.immich.version)} the tested range ${check.tested_lowest} to ${check.tested_highest}, so Immich settings can be read but not changed. Set PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true to lift this.`,
    };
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

function mergeText(mode: MergeModeInfo): { label: string; text: string } {
  if (mode.blocked !== null) {
    return { label: "Merge refused", text: mode.blocked };
  }
  if (mode.dryRun) {
    return { label: "Dry-run", text: `Merges are only simulated. ${mode.reason}` };
  }
  return { label: "Merge enabled", text: "Merges are sent to Immich." };
}

function KeyCard({ status }: { status: Status }) {
  const { key, modes } = status;
  const settings = settingsMode(status);
  const mode = mergeMode(status);
  const merge = mergeText(mode);
  return (
    <Card title="API key">
      <Row label="Present">
        <Badge ok={key.present}>{key.present ? "yes" : "no"}</Badge>
      </Row>
      {key.permissions !== null && <Chips items={key.permissions} />}
      {key.error !== null && <Note>{key.error}</Note>}
      <Row label="Merge mode">
        <Badge ok={!mode.dryRun && mode.blocked === null}>{merge.label}</Badge>
      </Row>
      <Note>{merge.text}</Note>
      {!status.version_check.merge_allowed && mode.blocked === null && (
        <Note>
          {versionSubject(status.immich.version)}{" "}
          the tested range {status.version_check.tested_lowest} to {status.version_check.tested_highest}, so live merging is refused. Set PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true to lift this.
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
