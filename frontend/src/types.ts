export interface Settings {
  schema_version: number;
  default_distance_cap: number;
  merge_chunk_size: number;
  dry_run: boolean;
  theme: "dark" | "light";
  allow_immich_config_writes: boolean;
}

export interface KeyStatus {
  present: boolean;
  permissions: string[] | null;
  error: string | null;
}

export interface Status {
  tool: { version: string; config_dir: string; settings_error: string | null };
  settings: Settings;
  immich: {
    url: string | null;
    external_url: string | null;
    reachable: boolean;
    version: string | null;
    error: string | null;
  };
  key: KeyStatus;
  admin_key: KeyStatus;
  modes: {
    merge_enabled: boolean;
    settings_readable: boolean;
    settings_writable: boolean;
  };
  database: {
    reachable: boolean;
    schema_ok: boolean;
    missing: string[];
    counts: Record<string, number>;
    error: string | null;
  };
}

export interface FaceSetting {
  key: string;
  scope: "admin" | "user";
  kind: "bool" | "int" | "float" | "str";
  minimum: number | null;
  maximum: number | null;
  title: string;
  meaning: string;
  effect: string;
  follow_up: string;
  destructive_follow_up: boolean;
  readable: boolean;
  value: unknown;
  default: unknown;
  source: string;
  writable: boolean;
  write_block: string | null;
}

export interface QueueStatus {
  name: string;
  active: number;
  waiting: number;
  paused: boolean;
  running: boolean;
}

export interface FaceSettingsDocument {
  settings: FaceSetting[];
  sources_known: boolean;
  config_file: boolean | null;
  queues: QueueStatus[] | null;
  recognition_running: boolean;
  links: { settings: string; queues: string } | null;
  errors: string[];
}

export interface Change {
  path: string;
  before: unknown;
  after: unknown;
}

export interface Preview {
  key: string;
  value: unknown;
  changes: Change[];
  fingerprint: string;
}

export interface ApplyResult {
  key: string;
  before: unknown;
  after: unknown;
  change_id: number | string;
  follow_up: string;
}

export interface ChangeRecord {
  id: number | string;
  created_at: string;
  path: string;
  before: unknown;
  after: unknown;
  outcome: string;
}
