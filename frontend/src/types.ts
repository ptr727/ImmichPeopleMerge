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
  tool: { version: string; config_dir: string };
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
