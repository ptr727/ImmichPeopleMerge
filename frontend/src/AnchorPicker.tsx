import { useEffect, useId, useRef, useState } from "react";
import { faceUrl, getJson, isAbort, messageOf } from "./api";
import { ChevronIcon } from "./icons";
import { useDebounced } from "./hooks";
import type { PeoplePage, Person } from "./types";

const number = new Intl.NumberFormat("en-US");
export const PEOPLE_LIMIT = 50;
export const SEARCH_DEBOUNCE_MS = 200;

function PersonRow({ person, active, id, onPick }: { person: Person; active: boolean; id: string; onPick: () => void }) {
  return (
    <li
      id={id}
      role="option"
      aria-selected={active}
      onMouseDown={(event) => event.preventDefault()}
      onClick={onPick}
      className={`flex cursor-pointer items-center gap-3 px-3 py-1.5 ${active ? "bg-raised" : ""}`}
    >
      <img src={faceUrl(person.thumbnail_face_id, 160)} alt="" width={36} height={36} className="h-9 w-9 shrink-0 rounded object-cover" />
      <span className={`min-w-0 flex-1 truncate ${person.name ? "font-medium" : "text-muted italic"}`}>{person.name || "Unnamed"}</span>
      <span className="text-xs text-muted tabular-nums">{number.format(person.face_count)} faces</span>
    </li>
  );
}

interface Props {
  anchor: Person | null;
  loading: boolean;
  onPick: (person: Person) => void;
  openInitially: boolean;
}

export default function AnchorPicker({ anchor, loading, onPick, openInitially }: Props) {
  const [open, setOpen] = useState(openInitially);
  const [query, setQuery] = useState("");
  const [highlight, setHighlight] = useState(0);
  const [result, setResult] = useState<{ query: string; page: PeoplePage | null; error: string | null } | null>(null);
  const debounced = useDebounced(query, SEARCH_DEBOUNCE_MS);
  const base = useId();
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    getJson<PeoplePage>(`/api/people?q=${encodeURIComponent(debounced)}&limit=${PEOPLE_LIMIT}`, controller.signal).then(
      (page) => setResult({ query: debounced, page, error: null }),
      (error: unknown) => {
        if (!isAbort(error)) setResult({ query: debounced, page: null, error: messageOf(error) });
      },
    );
    return () => controller.abort();
  }, [debounced, open]);

  // The previous list stays until the new one arrives, so the popup never blanks while typing.
  const people = result?.page?.people ?? [];
  const pending = result === null || result.query !== debounced;
  const choose = (person: Person) => {
    setOpen(false);
    setQuery("");
    onPick(person);
  };

  return (
    <div className="relative">
      <button
        type="button"
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => {
          setOpen((previous) => !previous);
          requestAnimationFrame(() => input.current?.focus());
        }}
        className="flex h-12 w-64 items-center gap-3 rounded-md border border-line bg-panel px-2 text-left hover:bg-raised focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
      >
        {anchor ? (
          <img src={faceUrl(anchor.thumbnail_face_id, 160)} alt="" width={36} height={36} className="h-9 w-9 shrink-0 rounded object-cover" />
        ) : (
          <span className="h-9 w-9 shrink-0 rounded bg-raised" />
        )}
        <span className="min-w-0 flex-1">
          <span className="block text-[10px] leading-3 tracking-wide text-muted uppercase">Anchor</span>
          <span className="block truncate text-sm font-semibold">
            {anchor ? anchor.name || "Unnamed" : loading ? "Loading..." : "Choose a person"}
          </span>
        </span>
        {anchor && <span className="text-xs text-muted tabular-nums">{number.format(anchor.face_count)} faces</span>}
        <ChevronIcon className="text-muted" />
      </button>
      {open && (
        <div className="absolute top-full left-0 z-30 mt-1 w-96 rounded-md border border-line bg-panel shadow-xl">
          <input
            ref={input}
            role="combobox"
            aria-expanded
            aria-controls={`${base}-list`}
            aria-autocomplete="list"
            aria-activedescendant={people[highlight] ? `${base}-${people[highlight].id}` : undefined}
            aria-label="Search people by name or id"
            placeholder="Search by name or id"
            value={query}
            autoFocus
            onChange={(event) => {
              setQuery(event.target.value);
              setHighlight(0);
            }}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                setHighlight((previous) => Math.min(people.length - 1, previous + 1));
              } else if (event.key === "ArrowUp") {
                event.preventDefault();
                setHighlight((previous) => Math.max(0, previous - 1));
              } else if (event.key === "Enter" && people[highlight]) {
                event.preventDefault();
                choose(people[highlight]);
              } else if (event.key === "Escape") {
                event.stopPropagation();
                setOpen(false);
              }
            }}
            className="w-full rounded-t-md border-b border-line bg-surface px-3 py-2 text-sm focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
          />
          <ul id={`${base}-list`} role="listbox" aria-label="People" className="max-h-96 overflow-y-auto py-1" aria-busy={pending}>
            {people.map((person, index) => (
              <PersonRow key={person.id} person={person} id={`${base}-${person.id}`} active={index === highlight} onPick={() => choose(person)} />
            ))}
            {result?.error && <li className="px-3 py-2 text-sm text-bad-fg">{result.error}</li>}
            {result?.page && people.length === 0 && !pending && <li className="px-3 py-2 text-sm text-muted">No people match.</li>}
            {result === null && <li className="skeleton mx-3 my-2 h-9 rounded" />}
          </ul>
          {result?.page && (
            <p className="border-t border-line px-3 py-1.5 text-xs text-muted">
              {people.length} of {number.format(result.page.total)} people
            </p>
          )}
        </div>
      )}
    </div>
  );
}
