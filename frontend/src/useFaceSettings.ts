import type { ChangeRecord, FaceSettingsDocument } from "./types";
import { usePolled } from "./usePolled";

export function useFaceSettings() {
  return usePolled<FaceSettingsDocument>("/api/face-settings");
}

export function useChanges() {
  return usePolled<ChangeRecord[]>("/api/face-settings/changes");
}
