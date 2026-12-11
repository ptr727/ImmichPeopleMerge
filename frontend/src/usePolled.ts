import { useCallback, useEffect, useRef, useState } from "react";
import { getJson, messageOf } from "./api";

export const POLL_MS = 10_000;

export interface PolledState<T> {
  data: T | null;
  error: string | null;
  refetch: () => void;
}

// Previous data stays in state while a refetch runs or fails, so the page never blanks.
export function usePolled<T>(url: string): PolledState<T> {
  const [state, setState] = useState<{ data: T | null; error: string | null }>({ data: null, error: null });
  const loadRef = useRef<() => void>(() => undefined);

  useEffect(() => {
    let active = true;
    const load = () => {
      getJson<T>(url).then(
        (data) => {
          if (active) setState({ data, error: null });
        },
        (error: unknown) => {
          if (active) setState((previous) => ({ data: previous.data, error: messageOf(error) }));
        },
      );
    };
    loadRef.current = load;
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [url]);

  const refetch = useCallback(() => loadRef.current(), []);
  return { data: state.data, error: state.error, refetch };
}
