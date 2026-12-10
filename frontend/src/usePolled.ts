import { useCallback, useEffect, useRef, useState } from "react";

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
      fetch(url)
        .then((response) => {
          if (!response.ok) throw new Error(`Request to ${url} failed with HTTP ${response.status}`);
          return response.json() as Promise<T>;
        })
        .then(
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
