import { useEffect, useState } from "react";
import type { Status } from "./types";

export const POLL_MS = 10_000;

export interface StatusState {
  data: Status | null;
  error: string | null;
}

async function fetchStatus(): Promise<Status> {
  const response = await fetch("/api/status");
  if (!response.ok) {
    throw new Error(`Status request failed with HTTP ${response.status}`);
  }
  return (await response.json()) as Status;
}

// Previous data stays in state while a refetch runs or fails, so the page never blanks.
export function useStatus(): StatusState {
  const [state, setState] = useState<StatusState>({ data: null, error: null });

  useEffect(() => {
    let active = true;
    const load = () => {
      fetchStatus().then(
        (data) => {
          if (active) setState({ data, error: null });
        },
        (error: unknown) => {
          if (active) {
            const message = error instanceof Error ? error.message : String(error);
            setState((previous) => ({ data: previous.data, error: message }));
          }
        },
      );
    };
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  return state;
}
