import { useState } from "react";
import type { ReactNode } from "react";
import type { ApplyResult, ChangeRecord, FaceSetting, FaceSettingsDocument, Preview, Settings, Status } from "./types";
import { Card, Note, Row } from "./ui";
import { useChanges, useFaceSettings } from "./useFaceSettings";
import { usePolled } from "./usePolled";

const focus = "focus:outline-none focus-visible:ring-2 focus-visible:ring-accent";
const buttonClass = `rounded bg-raised px-3 py-1 text-sm font-medium hover:bg-line disabled:opacity-50 ${focus}`;
const inputClass = `rounded border border-line bg-surface px-2 py-1 text-sm ${focus}`;

const SOURCES = ["default", "database", "file", "env", "user preference", "unknown"];

export function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "not set";
  if (typeof value === "boolean") return value ? "On" : "Off";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

async function request<T>(url: string, method: string, body?: unknown): Promise<T> {
  const response = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = `Request failed with HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: unknown };
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      // The body was not JSON, so the HTTP status stands as the message.
    }
    throw new RequestError(response.status, detail);
  }
  return (await response.json()) as T;
}

class RequestError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function Alert({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="rounded border border-bad-fg bg-bad-bg p-3 text-sm text-bad-fg">
      {children}
    </div>
  );
}

function SettingCard({ setting, onApplied }: { setting: FaceSetting; onApplied: () => void }) {
  const [draft, setDraft] = useState<string | boolean>(
    setting.kind === "bool" ? setting.value === true : setting.value === null || setting.value === undefined ? "" : String(setting.value),
  );
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<ApplyResult | null>(null);
  const inputId = `edit-${setting.key}`;
  const source = SOURCES.includes(setting.source) ? setting.source : "unknown";

  const edit = (value: string | boolean) => {
    setDraft(value);
    setPreview(null);
    setSuccess(null);
    setError(null);
  };

  const parsed = (): unknown => {
    if (setting.kind === "bool") return draft === true;
    if (setting.kind === "str") return draft;
    const number = Number(draft);
    if (String(draft).trim() === "" || Number.isNaN(number)) throw new Error("Enter a number.");
    return number;
  };

  const runPreview = async () => {
    setBusy(true);
    setError(null);
    setSuccess(null);
    try {
      setPreview(await request<Preview>("/api/face-settings/preview", "POST", { key: setting.key, value: parsed() }));
    } catch (e) {
      setPreview(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const runApply = async () => {
    if (preview === null) return;
    setBusy(true);
    setError(null);
    try {
      const result = await request<ApplyResult>("/api/face-settings/apply", "POST", {
        key: preview.key,
        value: preview.value,
        fingerprint: preview.fingerprint,
      });
      setPreview(null);
      setSuccess(result);
      onApplied();
    } catch (e) {
      if (e instanceof RequestError && e.status === 409) {
        setPreview(null);
        // A 409 means the preview no longer describes Immich; the server's detail says why.
        setError(e.message);
      } else {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={setting.title}>
      <Row label="Current value">{setting.readable ? formatValue(setting.value) : "could not be read"}</Row>
      <Row label="Default">{formatValue(setting.default)}</Row>
      <Row label="Source">
        <span className="rounded bg-raised px-2 py-0.5 text-xs font-medium">{source}</span>
      </Row>
      <p>{setting.meaning}</p>
      <p className="text-muted">{setting.effect}</p>
      <div>
        <h3 className="font-medium">What to run afterwards</h3>
        <p>
          {setting.destructive_follow_up && (
            <span className="mr-2 rounded border border-warn-fg bg-warn-bg px-2 py-0.5 text-xs font-bold text-warn-fg">
              Destructive
            </span>
          )}
          {setting.follow_up}
        </p>
      </div>
      {!setting.writable ? (
        <Note>{setting.write_block ?? "This setting cannot be changed from here."}</Note>
      ) : (
        <div className="space-y-2 border-t border-line pt-2">
          {setting.kind === "bool" ? (
            <label htmlFor={inputId} className="flex items-center gap-2">
              <input
                id={inputId}
                type="checkbox"
                checked={draft === true}
                disabled={busy}
                onChange={(e) => edit(e.target.checked)}
                className={focus}
              />
              New value: {formatValue(draft === true)}
            </label>
          ) : (
            <div className="flex items-center gap-2">
              <label htmlFor={inputId}>New value</label>
              <input
                id={inputId}
                type={setting.kind === "str" ? "text" : "number"}
                min={setting.minimum ?? undefined}
                max={setting.maximum ?? undefined}
                step={setting.kind === "float" ? 0.01 : setting.kind === "int" ? 1 : undefined}
                value={String(draft)}
                disabled={busy}
                onChange={(e) => edit(e.target.value)}
                className={`w-40 ${inputClass}`}
              />
            </div>
          )}
          <div className="flex gap-2">
            <button type="button" className={buttonClass} disabled={busy} onClick={() => void runPreview()}>
              Preview change
            </button>
          </div>
          {preview !== null && (
            <div className="space-y-2 rounded border border-line bg-surface p-2">
              {preview.changes.length === 0 ? (
                <p>No change: the setting already has this value.</p>
              ) : (
                <ul>
                  {preview.changes.map((change) => (
                    <li key={change.path} className="break-all">
                      {change.path}: {formatValue(change.before)} -&gt; {formatValue(change.after)}
                    </li>
                  ))}
                </ul>
              )}
              <div className="flex gap-2">
                <button type="button" className={buttonClass} disabled={busy} onClick={() => void runApply()}>
                  Apply
                </button>
                <button type="button" className={buttonClass} disabled={busy} onClick={() => setPreview(null)}>
                  Cancel
                </button>
              </div>
            </div>
          )}
          {error !== null && <Alert>{error}</Alert>}
          {success !== null && (
            <p role="status" className="rounded border border-ok-fg bg-ok-bg p-2 text-ok-fg">
              Applied. What to run afterwards: {success.follow_up}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}

function QueueSection({ doc }: { doc: FaceSettingsDocument }) {
  // Immich's queue names for the two face jobs; the backend sends no others.
  const labels: Record<string, string> = { faceDetection: "Face detection", facialRecognition: "Facial recognition" };
  const label = (name: string) => labels[name] ?? name;
  return (
    <Card title="Queue status">
      {doc.recognition_running && (
        <p role="status" className="rounded border border-warn-fg bg-warn-bg p-2 text-warn-fg">
          Face detection or recognition is running. Merging now can race with it.
        </p>
      )}
      {doc.queues === null ? (
        <Note>The queue status could not be read.</Note>
      ) : (
        doc.queues.map((queue) => (
          <Row key={queue.name} label={label(queue.name)}>
            {queue.active} active, {queue.waiting} waiting{queue.paused ? ", paused" : ""}
          </Row>
        ))
      )}
      {doc.links !== null && (
        <div className="flex flex-wrap gap-4">
          <a href={doc.links.settings} target="_blank" rel="noreferrer" className={`text-accent underline ${focus}`}>
            Open Immich settings
          </a>
          <a href={doc.links.queues} target="_blank" rel="noreferrer" className={`text-accent underline ${focus}`}>
            Open Immich job queues
          </a>
        </div>
      )}
    </Card>
  );
}

function ToolSettings({ onChanged }: { onChanged: () => void }) {
  const { data, error, refetch } = usePolled<Status>("/api/status");
  const [busy, setBusy] = useState(false);
  const [putError, setPutError] = useState<string | null>(null);

  const toggle = async (value: boolean) => {
    setBusy(true);
    setPutError(null);
    try {
      await request<Settings>("/api/settings", "PUT", { allow_immich_config_writes: value });
      refetch();
      onChanged();
    } catch (e) {
      setPutError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title="Tool settings">
      {data === null ? (
        <p>{error ?? "Loading..."}</p>
      ) : (
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={data.settings.allow_immich_config_writes}
            disabled={busy}
            onChange={(e) => void toggle(e.target.checked)}
            className={focus}
          />
          Allow this tool to change Immich settings
        </label>
      )}
      <Note>
        Server settings also need adminConfig.update on the admin key. Your account&apos;s settings also need
        userPreference.update on the API key. A setting set by Immich&apos;s config file or an environment variable
        cannot be changed. No setting can be changed on an Immich version outside the tested range unless
        PEOPLEMERGE_ALLOW_UNTESTED_VERSION=true is set.
      </Note>
      {data !== null && data.tool.settings_error !== null && <Alert>{data.tool.settings_error}</Alert>}
      {putError !== null && <Alert>{putError}</Alert>}
    </Card>
  );
}

function RecentChanges({ data, error }: { data: ChangeRecord[] | null; error: string | null }) {
  return (
    <Card title="Recent changes">
      {data === null ? (
        <p>{error ?? "Loading..."}</p>
      ) : data.length === 0 ? (
        <Note>No changes yet.</Note>
      ) : (
        <ul className="space-y-1">
          {data.map((change) => (
            <li key={change.id} className="break-all">
              <time dateTime={change.created_at} className="text-muted">
                {change.created_at}
              </time>{" "}
              {change.path}: {formatValue(change.before)} -&gt; {formatValue(change.after)} ({change.outcome})
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function SettingsPage() {
  const { data, error, refetch } = useFaceSettings();
  const changes = useChanges();

  const applied = () => {
    refetch();
    changes.refetch();
  };

  const admin = data?.settings.filter((s) => s.scope === "admin") ?? [];
  const user = data?.settings.filter((s) => s.scope === "user") ?? [];

  return (
    <div className="space-y-4">
      {error !== null && <Alert>{error}</Alert>}
      {data === null ? (
        error === null && <p>Loading...</p>
      ) : (
        <>
          <QueueSection doc={data} />
          {data.errors.length > 0 && (
            <section aria-label="Errors">
              <ul className="space-y-1">
                {data.errors.map((message) => (
                  <li key={message}>
                    <Alert>{message}</Alert>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {admin.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xl font-semibold">Immich server (all users)</h2>
              <div className="grid gap-4 md:grid-cols-2">
                {admin.map((s) => (
                  <SettingCard key={s.key} setting={s} onApplied={applied} />
                ))}
              </div>
            </section>
          )}
          {user.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xl font-semibold">Your account</h2>
              <div className="grid gap-4 md:grid-cols-2">
                {user.map((s) => (
                  <SettingCard key={s.key} setting={s} onApplied={applied} />
                ))}
              </div>
            </section>
          )}
        </>
      )}
      <ToolSettings onChanged={refetch} />
      <RecentChanges data={changes.data} error={changes.error} />
    </div>
  );
}
