import type { Status } from "./types";
import { usePolled, type PolledState } from "./usePolled";

export type StatusState = PolledState<Status>;

export function useStatus(): StatusState {
  return usePolled<Status>("/api/status");
}
