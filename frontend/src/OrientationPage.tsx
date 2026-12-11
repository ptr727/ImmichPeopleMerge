import { useVirtualizer } from "@tanstack/react-virtual";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from "react";
import { getJsonDetailed, isAbort, messageOf, postJson, suspectsUrl } from "./api";
import Busy from "./Busy";
import { GAP, PAD } from "./CandidateGrid";
import { Segmented } from "./controls";
import { useFocusTrap, useSize } from "./hooks";
import { cardRows, columnsFor, moveFocus, rowIndexOf, stretchedSize, type MoveKey } from "./logic";
import { plural } from "./merge";
import Modal, { buttonClass, primaryClass } from "./Modal";
import SuspectCard, {
  CARD_WIDTH,
  DEFAULT_SUSPECT_QUERY,
  EMPTY_REVIEW,
  FACE_FILTERS,
  SOURCES,
  STATUSES,
  SUSPECTS_PAGE,
  acceptedEntries,
  angleForKey,
  cardHeight,
  canTurn,
  clearAccepted,
  drop,
  pick,
  queryKey,
  reconcile,
  sourceLabel,
  statusLabel,
  toggleAccept,
  type Review,
  type ReviewEntry,
} from "./SuspectCard";
import { missingPages, pagesForRange } from "./people";
import type { FaceFilter, ImportResult, ScanResult, SearchResult, StatusChange, Suspect, SuspectQuery, SuspectSource, SuspectStatus, SuspectsPage, Turn } from "./types";

const AHEAD = 40;
export const SEARCH_PRESETS = ["a photo rotated sideways", "an upside-down photo"] as const;
// Immich's smart search answers at most this many results, and the route refuses a larger limit.
export const SEARCH_LIMIT_MAX = 1000;
export const SEARCH_LIMIT_DEFAULT = 100;

// Everything the tab remembers lives in the app, so it survives a visit to another tab.
// The picked and accepted turns are held here and nowhere else, so a reload of the page drops them; nothing was sent.
export interface OrientationSession {
  query: SuspectQuery;
  setQuery: (patch: Partial<SuspectQuery>) => void;
  review: Review;
  setReview: Dispatch<SetStateAction<Review>>;
  focusIndex: number;
  setFocusIndex: (index: number) => void;
  // The grid's scroll offset, so coming back finds the same place.
  scroll: MutableRefObject<number>;
}

export function useOrientationSession(): OrientationSession {
  const [query, setQueryState] = useState<SuspectQuery>(DEFAULT_SUSPECT_QUERY);
  const [review, setReview] = useState<Review>(EMPTY_REVIEW);
  const [focusIndex, setFocusIndex] = useState(0);
  const scroll = useRef(0);
  const setQuery = useCallback((patch: Partial<SuspectQuery>) => {
    // A different listing starts at its top.
    scroll.current = 0;
    setFocusIndex(0);
    setQueryState((previous) => ({ ...previous, ...patch }));
  }, []);
  return { query, setQuery, review, setReview, focusIndex, setFocusIndex, scroll };
}

interface Listing {
  key: string;
  total: number | null;
  counts: SuspectsPage["counts"] | null;
  pages: Map<number, Suspect[]>;
  error: string | null;
}

const emptyListing = (key: string): Listing => ({ key, total: null, counts: null, pages: new Map(), error: null });

export interface SuspectListing {
  total: number | null;
  counts: SuspectsPage["counts"] | null;
  pages: ReadonlyMap<number, readonly Suspect[]>;
  error: string | null;
  ensure: (first: number, last: number, ahead?: number) => void;
  // Shows a status the server has already answered with, until the read after it lands.
  patch: (assetId: string, status: SuspectStatus) => void;
}

export function suspectAt(pages: ReadonlyMap<number, readonly Suspect[]>, index: number): Suspect | null {
  return pages.get(Math.floor(index / SUSPECTS_PAGE))?.[index % SUSPECTS_PAGE] ?? null;
}

// The queue for one filter, loaded page by page.
// A new `version` reads every loaded page again and keeps showing the old ones until their answers arrive,
// so a dismiss or a source's answer never blanks the grid.
export function useSuspects(query: SuspectQuery, version: number): SuspectListing {
  const key = queryKey(query);
  const [state, setState] = useState<Listing>(() => emptyListing(""));
  const inflight = useRef(new Set<number>());
  const abort = useRef<AbortController | null>(null);
  const latest = useRef({ key, version, query });
  const loaded = useRef<Listing>(state);
  useEffect(() => {
    latest.current = { key, version, query };
    loaded.current = state;
  });

  const fetchPage = useCallback((page: number, forKey: string, forVersion: number, forQuery: SuspectQuery, signal: AbortSignal) => {
    inflight.current.add(page);
    getJsonDetailed<SuspectsPage>(suspectsUrl(forQuery, page * SUSPECTS_PAGE, SUSPECTS_PAGE), signal)
      .then(
        (data) =>
          setState((previous) => {
            // An answer for a filter or a version that is no longer current belongs to nothing.
            if (forKey !== latest.current.key || forVersion !== latest.current.version) return previous;
            const pages = new Map(previous.key === forKey ? previous.pages : []);
            pages.set(page, data.suspects);
            for (const held of [...pages.keys()]) if (held * SUSPECTS_PAGE >= Math.max(data.total, 1)) pages.delete(held);
            return { key: forKey, total: data.total, counts: data.counts, pages, error: null };
          }),
        (error: unknown) => {
          if (isAbort(error) || forKey !== latest.current.key || forVersion !== latest.current.version) return;
          setState((previous) => ({ ...(previous.key === forKey ? previous : emptyListing(forKey)), error: messageOf(error) }));
        },
      )
      .finally(() => inflight.current.delete(page));
  }, []);

  useEffect(() => {
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    inflight.current = new Set();
    const { key: forKey, version: forVersion, query: forQuery } = latest.current;
    const held = loaded.current.key === forKey ? [...loaded.current.pages.keys()] : [];
    for (const page of new Set([0, ...held])) fetchPage(page, forKey, forVersion, forQuery, controller.signal);
    return () => controller.abort();
  }, [key, version, fetchPage]);

  const current = state.key === key ? state : emptyListing(key);
  const { total, pages } = current;
  const ensure = useCallback(
    (first: number, last: number, ahead = 0) => {
      const controller = abort.current;
      if (total === null || controller === null) return;
      const { key: forKey, version: forVersion, query: forQuery } = latest.current;
      for (const page of missingPages(pagesForRange(first, last, total, ahead, SUSPECTS_PAGE), pages, inflight.current)) {
        fetchPage(page, forKey, forVersion, forQuery, controller.signal);
      }
    },
    [total, pages, fetchPage],
  );
  const patch = useCallback((assetId: string, status: SuspectStatus) => {
    setState((previous) => {
      const pages = new Map([...previous.pages].map(([page, held]) => [page, held.map((suspect) => (suspect.asset_id === assetId ? { ...suspect, status } : suspect))]));
      return { ...previous, pages };
    });
  }, []);
  return { total, counts: current.counts, pages, error: current.error, ensure, patch };
}

// What a source did to the queue, in the words of its answer.
export function queueChange(result: { added: number; updated: number; kept: number }): string {
  return `${result.added} added, ${result.updated} updated, ${result.kept} kept`;
}

export function scanNote(result: ScanResult): string {
  const parts = [`Duplicate scan: ${plural(result.pairs, "pair", "pairs")}, ${queueChange(result)}.`];
  if (result.unscored > 0) parts.push(`Not scored, so no proposed turn: ${plural(result.unscored, "pair", "pairs")}.`);
  if (result.error !== null) parts.push(`First failure: ${result.error}`);
  return parts.join(" ");
}

export function searchNote(result: SearchResult): string {
  return `Smart search: ${plural(result.results, "result", "results")}, ${queueChange(result)}, ${result.rejected} not an image the tab can turn.`;
}

export function importNote(result: ImportResult): string {
  return `Import: ${queueChange(result)}, ${plural(result.rejected.length, "row", "rows")} rejected.`;
}

// Shown rows of an import's rejections; the count above them says how many there are in all.
const REJECTED_SHOWN = 200;

type Running = { label: string; controller: AbortController } | null;

const field =
  "h-8 rounded border border-line bg-surface px-2 text-sm focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none";

interface SourcesProps {
  // Called after a source answered, so the grid reads the queue again.
  onChanged: () => void;
}

// The tab's source actions: the duplicate scan, smart search, and an import of an external detector's proposals.
// None runs at startup, so each is the user's to start.
export function OrientationSources({ onChanged }: SourcesProps) {
  const [running, setRunning] = useState<Running>(null);
  const [note, setNote] = useState<{ text: string; failed: boolean } | null>(null);
  const [dialog, setDialog] = useState<"search" | "import" | null>(null);
  const [prompt, setPrompt] = useState<string>(SEARCH_PRESETS[0]);
  // The field's own text, so a cleared field stays empty and invalid rather than becoming 0.
  const [limitText, setLimitText] = useState(String(SEARCH_LIMIT_DEFAULT));
  const limit = Number(limitText);
  const [csv, setCsv] = useState("");
  const [imported, setImported] = useState<ImportResult | null>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);

  async function run<T>(label: string, url: string, body: unknown, describe: (result: T) => string, inDialog: boolean): Promise<T | null> {
    const controller = new AbortController();
    setRunning({ label, controller });
    setNote(null);
    setDialogError(null);
    try {
      const result = await postJson<T>(url, body, controller.signal);
      setNote({ text: describe(result), failed: false });
      onChanged();
      return result;
    } catch (error) {
      const text = isAbort(error)
        ? `Stopped waiting. ${label} may still finish on the server, and Refresh then shows what it added.`
        : `${label} failed: ${messageOf(error)}`;
      if (inDialog && !isAbort(error)) setDialogError(text);
      else setNote({ text, failed: !isAbort(error) });
      return null;
    } finally {
      setRunning(null);
    }
  }

  const scan = () => void run<ScanResult>("The duplicate scan", "/api/orientation/scan", { source: "duplicates" }, scanNote, false);

  const search = async () => {
    const result = await run<SearchResult>("The smart search", "/api/orientation/search", { prompt: prompt.trim(), limit }, searchNote, true);
    if (result !== null) setDialog(null);
  };

  const importCsv = async () => {
    const result = await run<ImportResult>("The import", "/api/orientation/import", { csv }, importNote, true);
    if (result !== null) setImported(result);
  };

  const closeDialog = () => {
    running?.controller.abort();
    setDialog(null);
    setImported(null);
    setDialogError(null);
  };

  const openDialog = (which: "search" | "import") => {
    setDialog(which);
    setImported(null);
    setDialogError(null);
  };

  const busy = running !== null;
  const limitValid = limitText.trim() !== "" && Number.isInteger(limit) && limit >= 1 && limit <= SEARCH_LIMIT_MAX;

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-sm text-muted">Find suspects</span>
      <button type="button" className={buttonClass} disabled={busy} onClick={scan}>
        Scan duplicates
      </button>
      <button type="button" className={buttonClass} disabled={busy} onClick={() => openDialog("search")}>
        Smart search
      </button>
      <button type="button" className={buttonClass} disabled={busy} onClick={() => openDialog("import")}>
        Import CSV
      </button>
      {running !== null && dialog === null && <Busy label={`${running.label} is running`} onCancel={() => running.controller.abort()} />}
      {note !== null && running === null && (
        <p role="status" data-testid="source-note" className={`text-sm ${note.failed ? "text-bad-fg" : "text-muted"}`}>
          {note.text}
        </p>
      )}

      {dialog === "search" && (
        <Modal
          title="Smart search"
          onEscape={closeDialog}
          footer={
            <>
              <button type="button" className={buttonClass} onClick={closeDialog}>
                Cancel
              </button>
              <button type="button" className={primaryClass} disabled={busy || prompt.trim() === "" || !limitValid} onClick={() => void search()}>
                Search
              </button>
            </>
          }
        >
          <p className="text-muted">
            Queues the photos Immich's smart search ranks first for a prompt. A result proposes no turn, so you pick one on each card. This source is weak and noisy, but it needs
            nothing beyond the API.
          </p>
          <div className="flex flex-wrap gap-2" role="group" aria-label="Presets">
            {SEARCH_PRESETS.map((preset) => (
              <button key={preset} type="button" aria-pressed={prompt === preset} className={`${buttonClass} ${prompt === preset ? "ring-2 ring-accent" : ""}`} onClick={() => setPrompt(preset)}>
                {preset}
              </button>
            ))}
          </div>
          <label className="flex flex-col gap-1">
            <span className="text-muted">Prompt</span>
            <input type="text" value={prompt} maxLength={1000} onChange={(event) => setPrompt(event.target.value)} className={`${field} w-full`} />
          </label>
          <label className="flex items-center gap-2">
            <span className="text-muted">Result limit</span>
            <input
              type="number"
              min={1}
              max={SEARCH_LIMIT_MAX}
              value={limitText}
              onChange={(event) => setLimitText(event.target.value)}
              className={`${field} w-24 tabular-nums`}
            />
            <span className="text-xs text-muted">1 to {SEARCH_LIMIT_MAX}</span>
          </label>
          {running !== null && <Busy label={`${running.label} is running`} onCancel={() => running.controller.abort()} />}
          {dialogError !== null && (
            <p role="alert" className="text-bad-fg">
              {dialogError}
            </p>
          )}
        </Modal>
      )}

      {dialog === "import" && (
        <Modal
          title="Import proposals"
          onEscape={closeDialog}
          footer={
            imported === null ? (
              <>
                <button type="button" className={buttonClass} onClick={closeDialog}>
                  Cancel
                </button>
                <button type="button" className={primaryClass} disabled={busy || csv.trim() === ""} onClick={() => void importCsv()}>
                  Import
                </button>
              </>
            ) : (
              <button type="button" className={primaryClass} onClick={closeDialog}>
                Close
              </button>
            )
          }
        >
          {imported === null ? (
            <>
              <p className="text-muted">
                Paste or choose a CSV with the header <code className="font-mono">asset_id,turn,confidence</code>. A turn is 90, 180, or 270 clockwise, making the unedited photo
                upright as Immich draws it. The confidence is optional, from 0 to 1.
              </p>
              <label className="flex flex-col gap-1">
                <span className="text-muted">CSV</span>
                <textarea
                  value={csv}
                  rows={8}
                  spellCheck={false}
                  onChange={(event) => setCsv(event.target.value)}
                  className="w-full rounded border border-line bg-surface p-2 font-mono text-xs focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
                />
              </label>
              <label className="flex items-center gap-2">
                <span className="text-muted">Or choose a file</span>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  onChange={(event) => {
                    const chosen = event.target.files?.[0];
                    if (chosen) void chosen.text().then(setCsv, (error: unknown) => setDialogError(`The file could not be read: ${messageOf(error)}`));
                  }}
                  className="text-sm"
                />
              </label>
              {running !== null && <Busy label={`${running.label} is running`} onCancel={() => running.controller.abort()} />}
              {dialogError !== null && (
                <p role="alert" className="text-bad-fg">
                  {dialogError}
                </p>
              )}
            </>
          ) : (
            <>
              <p data-testid="import-summary">{importNote(imported)}</p>
              {imported.rejected.length > 0 && (
                <table className="w-full text-xs" aria-label="Rejected rows">
                  <thead>
                    <tr className="text-left text-muted">
                      <th className="py-1 pr-2 font-medium">Line</th>
                      <th className="py-1 pr-2 font-medium">Asset</th>
                      <th className="py-1 font-medium">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {imported.rejected.slice(0, REJECTED_SHOWN).map((row) => (
                      <tr key={`${row.line}-${row.asset_id}`} className="border-t border-line align-top">
                        <td className="py-1 pr-2 tabular-nums">{row.line}</td>
                        <td className="py-1 pr-2 font-mono break-all">{row.asset_id}</td>
                        <td className="py-1">{row.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {imported.rejected.length > REJECTED_SHOWN && <p className="text-muted">The first {REJECTED_SHOWN} rejected rows are shown.</p>}
            </>
          )}
        </Modal>
      )}
    </div>
  );
}

const keys: [string, string][] = [
  ["Arrows", "Move focus between cards"],
  ["2, 3, 4", "Pick a turn of 90°, 180°, or 270° clockwise"],
  ["1", "Return the card to its current picture, dropping its pick and any acceptance"],
  ["Enter", "Accept the picked turn, or un-accept an accepted one"],
  ["D", "Dismiss the suspect, or restore a dismissed one"],
  ["?", "Show this help"],
];

function OrientationHelp({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDivElement>(null);
  useFocusTrap(dialog);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-6" onClick={onClose}>
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="orientation-help-title"
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-lg rounded-lg border border-line bg-panel p-5 shadow-2xl outline-none"
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 id="orientation-help-title" className="text-lg font-semibold">
            Keyboard shortcuts
          </h2>
          <button type="button" onClick={onClose} className={buttonClass}>
            Close
          </button>
        </div>
        <table className="w-full text-sm" aria-label="Orientation">
          <tbody>
            {keys.map(([key, action]) => (
              <tr key={key} className="border-t border-line">
                <th scope="row" className="w-28 py-1.5 pr-3 text-left align-top font-medium">
                  <kbd className="rounded border border-line bg-surface px-1.5 py-0.5 font-mono text-xs">{key}</kbd>
                </th>
                <td className="py-1.5 text-muted">{action}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-3 text-xs text-muted">Turns are accepted one card at a time, so each preview is seen before its turn is sent.</p>
      </div>
    </div>
  );
}

interface Props {
  session: OrientationSession;
  externalUrl: string | null;
  // Opens the apply confirmation with the accepted turns, in the order they were accepted.
  // While it is missing, the apply action stays disabled and says why.
  onApply?: (accepted: ReviewEntry[]) => void;
}

export default function OrientationPage({ session, externalUrl, onApply }: Props) {
  const { query, setQuery, review, setReview, focusIndex: wantedFocus, setFocusIndex, scroll } = session;
  const [version, setVersion] = useState(0);
  const refresh = useCallback(() => setVersion((previous) => previous + 1), []);
  const listing = useSuspects(query, version);
  const { total, counts, pages, ensure, patch } = listing;
  const [scrollEl, setScrollEl] = useState<HTMLDivElement | null>(null);
  const [help, setHelp] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [busyIds, setBusyIds] = useState<ReadonlySet<string>>(new Set());
  // Read by the handlers, so a key pressed again before the answer is refused rather than sent twice.
  const busyRef = useRef(busyIds);
  const pendingFocus = useRef<number | null>(null);
  // The card index a dismiss or restore was made from, while the read after it may take that card away.
  const refocusAt = useRef<number | null>(null);
  const restored = useRef(false);
  // The callbacks read the review through this, so a pick does not hand every card new ones.
  const reviewRef = useRef(review);
  useEffect(() => {
    reviewRef.current = review;
    busyRef.current = busyIds;
  });

  // A fresh read drops the picks of suspects that no longer show pending or whose edits changed.
  useEffect(() => {
    const read = [...pages.values()].flat();
    if (read.length > 0) setReview((previous) => reconcile(previous, read));
  }, [pages, setReview]);

  const { width } = useSize(scrollEl);
  const columns = width > 0 ? columnsFor(width - PAD * 2, CARD_WIDTH, GAP) : 4;
  const cardWidth = stretchedSize(width - PAD * 2, CARD_WIDTH, GAP, columns);
  const count = total ?? 0;
  const rows = useMemo(() => cardRows(count, columns), [count, columns]);
  const focusIndex = Math.min(wantedFocus, Math.max(0, count - 1));
  const focusRow = rowIndexOf(rows, focusIndex);

  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollEl,
    estimateSize: () => cardHeight(cardWidth) + GAP,
    overscan: 2,
    paddingStart: PAD,
    paddingEnd: PAD,
  });
  useLayoutEffect(() => {
    virtualizer.measure();
  }, [virtualizer, cardWidth]);

  useLayoutEffect(() => {
    if (restored.current || scrollEl === null || total === null) return;
    restored.current = true;
    scrollEl.scrollTop = scroll.current;
  }, [scrollEl, total, scroll]);

  const items = virtualizer.getVirtualItems();
  const firstShown = items.length > 0 && rows[items[0].index] ? rows[items[0].index].first : 0;
  const lastShown = items.length > 0 && rows[items[items.length - 1].index] ? rows[items[items.length - 1].index].last : 0;
  useEffect(() => {
    if (items.length > 0) ensure(firstShown, lastShown, AHEAD);
  }, [ensure, firstShown, lastShown, items.length]);

  // A card that a filter no longer lists leaves the grid with the focus, which goes to the card now in its place.
  useEffect(() => {
    if (refocusAt.current === null || scrollEl === null) return;
    const active = document.activeElement;
    if (active !== null && active !== document.body && scrollEl.contains(active)) return;
    if (active === null || active === document.body) pendingFocus.current = Math.min(refocusAt.current, Math.max(0, count - 1));
    refocusAt.current = null;
  });

  // Runs after every render because the card to focus may only exist once its page has loaded.
  useEffect(() => {
    if (pendingFocus.current === null) return;
    const element = scrollEl?.querySelector<HTMLElement>(`[data-index="${pendingFocus.current}"]`);
    if (element) {
      element.focus({ preventScroll: true });
      pendingFocus.current = null;
    }
  });

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (help) {
        if (event.key === "Escape" || event.key === "?") {
          event.preventDefault();
          setHelp(false);
        }
        return;
      }
      const target = event.target instanceof HTMLElement ? event.target : document.body;
      if (target.closest("input, textarea, select, [contenteditable=true]")) return;
      if (document.querySelector('[aria-modal="true"]')) return;
      if (event.key === "?") {
        event.preventDefault();
        setHelp(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [help]);

  const onPick = useCallback(
    (suspect: Suspect, angle: 0 | Turn) => {
      if (!busyRef.current.has(suspect.asset_id)) setReview((previous) => pick(previous, suspect, angle));
    },
    [setReview],
  );

  const onAccept = useCallback(
    (suspect: Suspect) => {
      if (busyRef.current.has(suspect.asset_id)) return;
      if (!canTurn(suspect)) {
        setNote(`A suspect showing ${statusLabel(suspect.status).toLowerCase()} cannot be accepted.`);
        return;
      }
      if (!reviewRef.current.has(suspect.asset_id)) {
        setNote("Pick a turn first, with 2, 3, or 4.");
        return;
      }
      setReview((previous) => toggleAccept(previous, suspect));
    },
    [setReview],
  );

  const onDismiss = useCallback(
    (suspect: Suspect, index: number) => {
      if (busyRef.current.has(suspect.asset_id)) return;
      const restoring = suspect.status === "dismissed";
      if (!restoring && suspect.status !== "pending") {
        setNote(`A suspect showing ${statusLabel(suspect.status).toLowerCase()} cannot be dismissed.`);
        return;
      }
      const id = suspect.asset_id;
      busyRef.current = new Set(busyRef.current).add(id);
      setBusyIds((previous) => new Set(previous).add(id));
      setNote(null);
      postJson<StatusChange>(`/api/orientation/${restoring ? "restore" : "dismiss"}`, { asset_ids: [id] })
        .then(
          (result) => {
            if (result.changed.includes(id)) {
              patch(id, restoring ? "pending" : "dismissed");
              setReview((previous) => drop(previous, [id]));
              // Any status filter stops listing the card once it reads again, since its status is no longer the one filtered on.
              const leaves = query.status !== null;
              if (leaves && scrollEl?.querySelector(`[data-index="${index}"]`)?.contains(document.activeElement)) refocusAt.current = index;
              setNote(restoring ? "Restored to pending." : "Dismissed. The dismissed filter can restore it.");
            } else {
              const shown = result.skipped.find((item) => item.asset_id === id)?.status ?? null;
              setNote(
                shown === null ? "Not changed: the photo is no longer in the queue." : `Not changed: it shows ${statusLabel(shown).toLowerCase()} now.`,
              );
            }
            refresh();
          },
          (error: unknown) => setNote(`${restoring ? "Restore" : "Dismiss"} failed: ${messageOf(error)}`),
        )
        .finally(() => {
          const next = new Set(busyRef.current);
          next.delete(id);
          busyRef.current = next;
          setBusyIds((previous) => {
            const left = new Set(previous);
            left.delete(id);
            return left;
          });
        });
    },
    [setReview, refresh, patch, scrollEl, query.status],
  );

  const moveTo = useCallback(
    (next: number) => {
      pendingFocus.current = next;
      setFocusIndex(next);
      const row = rowIndexOf(rows, next);
      if (row >= 0) virtualizer.scrollToIndex(row, { align: "auto" });
      ensure(next, next, AHEAD);
    },
    [rows, setFocusIndex, virtualizer, ensure],
  );

  const onKey = useCallback(
    (event: React.KeyboardEvent, index: number, suspect: Suspect) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const angle = angleForKey(event.key);
      if (angle !== null) {
        event.preventDefault();
        onPick(suspect, angle);
      } else if (event.key === "Enter") {
        event.preventDefault();
        onAccept(suspect);
      } else if (event.key === "d" || event.key === "D") {
        event.preventDefault();
        onDismiss(suspect, index);
      } else if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) {
        event.preventDefault();
        moveTo(moveFocus(rows, count, index, event.key as MoveKey));
      }
    },
    [onPick, onAccept, onDismiss, moveTo, rows, count],
  );
  const onFocus = useCallback((index: number) => setFocusIndex(index), [setFocusIndex]);

  const accepted = acceptedEntries(review);
  const sourceTotal = counts === null ? null : SOURCES.reduce((sum, source) => sum + counts.source[source], 0);
  const withCount = (label: string, value: number | undefined) => (value === undefined ? label : `${label} ${value}`);
  const focusRendered = items.some((item) => item.index === focusRow);
  const noMatch = total === 0;

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="orientation-page">
      <div className="space-y-2 border-b border-line bg-panel px-3 py-2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Segmented<SuspectSource | "all">
            label="Source"
            value={query.source ?? "all"}
            onChange={(value) => setQuery({ source: value === "all" ? null : value })}
            options={[
              { value: "all", label: withCount("All", sourceTotal ?? undefined) },
              ...SOURCES.map((source) => ({ value: source, label: withCount(sourceLabel(source), counts?.source[source]) })),
            ]}
          />
          <Segmented<SuspectStatus | "all">
            label="Status"
            value={query.status ?? "all"}
            onChange={(value) => setQuery({ status: value === "all" ? null : value })}
            options={[
              ...STATUSES.map((status) => ({ value: status, label: withCount(statusLabel(status), counts?.status[status]) })),
              { value: "all", label: withCount("All", sourceTotal ?? undefined) },
            ]}
          />
          <span className="flex items-center gap-2 text-sm">
            <span className="text-muted">Faces</span>
            <Segmented<FaceFilter> label="Faces" value={query.faces} onChange={(faces) => setQuery({ faces })} options={FACE_FILTERS} />
          </span>
          <button type="button" className={buttonClass} onClick={refresh}>
            Refresh
          </button>
          <p className="ml-auto text-sm tabular-nums" aria-live="polite">
            <span data-testid="suspect-count" className="font-semibold">
              {total !== null ? plural(total, "suspect", "suspects") : listing.error !== null ? "Suspects unavailable" : "Loading suspects"}
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <OrientationSources onChanged={refresh} />
          <div className="ml-auto flex items-center gap-2 text-sm" data-testid="accepted-bar">
            <span data-testid="accepted-count" className="font-semibold tabular-nums">
              {plural(accepted.length, "turn", "turns")} accepted
            </span>
            <button type="button" className={buttonClass} disabled={accepted.length === 0} onClick={() => setReview((previous) => clearAccepted(previous))}>
              Clear
            </button>
            <button
              type="button"
              className={primaryClass}
              disabled={onApply === undefined || accepted.length === 0}
              aria-describedby={onApply === undefined ? "apply-unavailable" : undefined}
              onClick={() => onApply?.(accepted)}
            >
              Apply {plural(accepted.length, "turn", "turns")}
            </button>
            {onApply === undefined && (
              <span id="apply-unavailable" className="text-xs text-muted">
                Applying turns is not in this build yet.
              </span>
            )}
          </div>
        </div>
        {note !== null && (
          <p role="status" data-testid="orientation-note" className="text-sm text-muted">
            {note}
          </p>
        )}
        {listing.error !== null && total !== null && (
          <p role="alert" data-testid="suspects-error" className="text-sm text-bad-fg">
            The suspects could not be read again, so the grid shows the last read: {listing.error}
          </p>
        )}
      </div>
      <div className="relative min-h-0 flex-1">
        {listing.error !== null && total === null && (
          <div role="alert" className="m-6 max-w-xl rounded-lg border border-bad-fg bg-bad-bg p-4 text-sm text-bad-fg" data-testid="suspects-error">
            The suspects could not be loaded: {listing.error}
          </div>
        )}
        {noMatch && (
          <div className="flex h-full items-center justify-center p-6 text-center" data-testid="suspects-empty">
            <div className="max-w-md space-y-1">
              <h2 className="text-lg font-semibold">No suspect matches</h2>
              <p className="text-sm text-muted">Change the filters, or find suspects with a scan, a smart search, or an import.</p>
            </div>
          </div>
        )}
        <div
          ref={setScrollEl}
          role="grid"
          aria-label="Suspects"
          aria-rowcount={rows.length}
          aria-colcount={columns}
          tabIndex={focusRendered ? -1 : 0}
          data-testid="suspect-grid"
          hidden={noMatch}
          onScroll={(event) => {
            scroll.current = event.currentTarget.scrollTop;
          }}
          onFocus={(event) => {
            if (event.target === event.currentTarget && count > 0) {
              pendingFocus.current = focusIndex;
              virtualizer.scrollToIndex(Math.max(0, focusRow), { align: "auto" });
            }
          }}
          className="absolute inset-0 overflow-y-auto overscroll-contain outline-none"
        >
          <div style={{ height: virtualizer.getTotalSize(), position: "relative", width: "100%" }}>
            {items.map((item) => {
              const row = rows[item.index];
              if (row === undefined) return null;
              return (
                <div
                  key={item.key}
                  role="row"
                  aria-rowindex={item.index + 1}
                  className="flex"
                  style={{ position: "absolute", top: 0, left: 0, width: "100%", height: item.size, transform: `translateY(${item.start}px)`, paddingInline: PAD, gap: GAP }}
                >
                  {Array.from({ length: row.last - row.first + 1 }, (_, offset) => {
                    const index = row.first + offset;
                    const suspect = suspectAt(pages, index);
                    if (suspect === null) {
                      return <div key={`pending-${index}`} role="gridcell" aria-hidden="true" className="shrink-0 rounded-lg bg-raised" style={{ width: cardWidth, height: cardHeight(cardWidth) }} />;
                    }
                    return (
                      <SuspectCard
                        key={suspect.asset_id}
                        suspect={suspect}
                        index={index}
                        width={cardWidth}
                        entry={review.get(suspect.asset_id)}
                        focused={index === focusIndex}
                        busy={busyIds.has(suspect.asset_id)}
                        externalUrl={externalUrl}
                        onPick={onPick}
                        onAccept={onAccept}
                        onDismiss={onDismiss}
                        onFocus={onFocus}
                        onKey={onKey}
                      />
                    );
                  })}
                </div>
              );
            })}
          </div>
        </div>
      </div>
      {help && <OrientationHelp onClose={() => setHelp(false)} />}
    </div>
  );
}
