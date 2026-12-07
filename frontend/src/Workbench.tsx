import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import AnchorPicker from "./AnchorPicker";
import CandidateGrid, { DENSITIES, GAP, PAD, type Density, type Reveal } from "./CandidateGrid";
import DistanceSlider from "./DistanceSlider";
import { CheckIcon, PanelIcon } from "./icons";
import Inspector from "./Inspector";
import Lightbox from "./Lightbox";
import ShortcutHelp from "./ShortcutHelp";
import StorePanel from "./StorePanel";
import { clearJsonCache, useCandidates, useJson, useSize, useStore } from "./hooks";
import {
  applyRange,
  bandRange,
  buildRows,
  columnsFor,
  stretchedSize,
  filterCandidates,
  firstMatching,
  histogram,
  moveFocus,
  nearestVisible,
  rangeIds,
  selectionCounts,
  sliderBounds,
  sortCandidates,
  toggled,
  withIds,
  withoutIds,
  type Filters,
  type KindFilter,
  type MoveKey,
  type Row,
  type SortKey,
} from "./logic";
import type { Candidate, CandidatesResponse, Person, Status } from "./types";

export const HOVER_DWELL_MS = 300;
const EMPTY_BOUNDS = { min: 0, max: 0.6, initial: 0.4 };
const EMPTY_BINS = new Array<number>(60).fill(0);
const number = new Intl.NumberFormat("en-US");

// Everything here belongs to one result, identified by the response object, so a new response starts clean.
interface Selection {
  owner: CandidatesResponse | null;
  selected: Set<string>;
  dismissed: Set<string>;
  focusId: string | null;
  last: Candidate | null;
  rangeId: string | null;
  rangeBase: Set<string> | null;
}

const emptySelection = (owner: CandidatesResponse | null): Selection => ({
  owner,
  selected: new Set(),
  dismissed: new Set(),
  focusId: null,
  last: null,
  rangeId: null,
  rangeBase: null,
});

const nameOf = (person: Person | null): string => (person ? person.name || "Unnamed" : "...");

export function readAnchor(): string | null {
  const query = window.location.hash.split("?")[1] ?? "";
  return new URLSearchParams(query).get("anchor");
}

function useAnchorParam(): [string | null, (id: string) => void] {
  const [anchor, setAnchor] = useState<string | null>(readAnchor);
  useEffect(() => {
    const onChange = () => setAnchor(readAnchor());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  const choose = useCallback((id: string) => {
    window.history.replaceState(null, "", `#/?anchor=${encodeURIComponent(id)}`);
    setAnchor(id);
  }, []);
  return [anchor, choose];
}

function plural(count: number, one: string, many: string): string {
  return `${number.format(count)} ${count === 1 ? one : many}`;
}

export function mergeLabel(chosen: readonly Candidate[], anchorName: string): string {
  const people = chosen.filter((candidate) => candidate.kind === "person").length;
  const faces = chosen.length - people;
  if (chosen.length === 0) return "Merge selected";
  const what = [people > 0 ? plural(people, "person", "people") : null, faces > 0 ? plural(faces, "face", "faces") : null]
    .filter((part) => part !== null)
    .join(" and ");
  return `Merge ${what} → ${anchorName}`;
}

const chip =
  "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-sm font-medium focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none";

function Chip({ pressed, onClick, children }: { pressed: boolean; onClick: () => void; children: string }) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={`${chip} ${pressed ? "border-accent bg-raised text-fg" : "border-line text-muted hover:bg-raised"}`}
    >
      {pressed && <CheckIcon />}
      {children}
    </button>
  );
}

function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; title?: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex overflow-hidden rounded-full border border-line">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          aria-label={option.title}
          title={option.title}
          onClick={() => onChange(option.value)}
          className={`h-8 px-3 text-sm font-medium focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none focus-visible:ring-inset ${
            option.value === value ? "bg-raised text-fg underline decoration-2 underline-offset-4" : "text-muted hover:bg-raised"
          }`}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

function SkeletonGrid({ columns, size }: { columns: number; size: number }) {
  return (
    <div
      className="grid h-full content-start overflow-hidden p-3"
      style={{ gap: GAP, gridTemplateColumns: `repeat(${columns}, ${size}px)`, gridAutoRows: size }}
      aria-hidden="true"
      data-testid="grid-skeleton"
    >
      {Array.from({ length: columns * 15 }, (_, index) => (
        <div key={index} className="skeleton rounded-md" />
      ))}
    </div>
  );
}

interface ReadyProps {
  status: Status | null;
}

function Ready({ status }: ReadyProps) {
  const [anchorId, chooseAnchor] = useAnchorParam();
  const fetched = useCandidates(anchorId);
  const { error, loading, retry } = fetched;
  // With no anchor in the URL the old grid is not shown, whatever the hook still holds.
  const data = anchorId === null ? null : fetched.data;
  // The picker follows the URL, and everything tied to the grid follows the result that the grid shows.
  const resultAnchor = data?.anchor_id ?? null;
  const pending = useJson<Person>(anchorId ? `/api/people/${encodeURIComponent(anchorId)}` : null).data;
  const anchor = useJson<Person>(resultAnchor ? `/api/people/${encodeURIComponent(resultAnchor)}` : null).data;
  const mismatch = data !== null && anchorId !== resultAnchor;
  const externalUrl = status?.immich.external_url ?? null;

  const [kind, setKind] = useState<KindFilter>("both");
  const [unnamedOnly, setUnnamedOnly] = useState(true);
  const [includeHidden, setIncludeHidden] = useState(true);
  const [minFaces, setMinFaces] = useState(1);
  const [sort, setSort] = useState<SortKey>("distance");
  const [density, setDensity] = useState<Density>("medium");
  const [override, setOverride] = useState<{ owner: CandidatesResponse; value: number } | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(true);
  const [fraction, setFraction] = useState(0.35);
  const [sel, setSel] = useState<Selection>(() => emptySelection(null));
  const [hoverState, setHoverState] = useState<{ owner: CandidatesResponse; candidate: Candidate } | null>(null);
  const [lightbox, setLightbox] = useState<{ zoomed: boolean } | null>(null);
  const [help, setHelp] = useState(false);
  const [reveal, setReveal] = useState<Reveal | null>(null);

  const [gridEl, setGridEl] = useState<HTMLDivElement | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const dwell = useRef<ReturnType<typeof setTimeout> | null>(null);
  const nonce = useRef(0);
  const pointer = useRef<{ x: number; y: number } | null>(null);

  const bounds = useMemo(() => (data ? sliderBounds(data.candidates, data.cap) : EMPTY_BOUNDS), [data]);
  const sliderValue = data && override?.owner === data ? override.value : bounds.initial;
  const scoped = sel.owner === data ? sel : emptySelection(data);
  const hover = hoverState !== null && hoverState.owner === data ? hoverState.candidate : null;

  const chipFilters = useMemo<Filters>(
    () => ({ kind, unnamedOnly, includeHidden, minFaces, maxDistance: Number.POSITIVE_INFINITY }),
    [kind, unnamedOnly, includeHidden, minFaces],
  );
  const sorted = useMemo(() => (data ? sortCandidates(data.candidates, sort) : []), [data, sort]);
  const bins = useMemo(
    () => (data ? histogram(filterCandidates(data.candidates, chipFilters), bounds.min, bounds.max) : EMPTY_BINS),
    [data, chipFilters, bounds],
  );
  const visible = useMemo(() => filterCandidates(sorted, { ...chipFilters, maxDistance: sliderValue }), [sorted, chipFilters, sliderValue]);

  const { size: cardSize } = DENSITIES[density];
  const { width: gridWidth } = useSize(gridEl);
  // Until the grid is measured a typical column count keeps the first paint close to the final one.
  const columns = gridWidth > 0 ? columnsFor(gridWidth - PAD * 2, cardSize, GAP) : 8;
  const stretched = stretchedSize(gridWidth - PAD * 2, cardSize, GAP, columns);
  const rows = useMemo(() => buildRows(visible, sort, columns), [visible, sort, columns]);

  const focusedAt = scoped.focusId === null ? -1 : visible.findIndex((candidate) => candidate.id === scoped.focusId);
  // A focused card that the slider hides leaves no focus, and the keys that act on a card do nothing until it moves.
  const focusHidden = scoped.focusId !== null && focusedAt < 0;
  const focusIndex = focusHidden ? -1 : focusedAt >= 0 ? focusedAt : visible.length > 0 ? 0 : -1;
  const focused = focusIndex >= 0 ? visible[focusIndex] : null;
  const resting = useMemo(() => firstMatching(sorted, chipFilters), [sorted, chipFilters]);
  // The inspector never follows the slider: a hidden focus keeps its last card, and no focus shows the first card.
  const inspected = hover ?? (scoped.focusId === null ? resting : (focused ?? scoped.last));
  const counts = useMemo(() => selectionCounts(scoped.selected, visible), [scoped.selected, visible]);
  const anchorName = nameOf(anchor);

  const update = useCallback(
    (change: (base: Selection) => Selection) => {
      setSel((previous) => change(previous.owner === data ? previous : emptySelection(data)));
    },
    [data],
  );

  const bandAllSelected = useCallback(
    (row: Extract<Row, { type: "band" }>) => {
      const ids = rangeIds(visible, row.first, row.last, scoped.dismissed);
      return ids.length > 0 && ids.every((id) => scoped.selected.has(id));
    },
    [visible, scoped.dismissed, scoped.selected],
  );

  const cancelDwell = useCallback(() => {
    if (dwell.current !== null) clearTimeout(dwell.current);
    dwell.current = null;
  }, []);

  const doReveal = useCallback((index: number, focus: boolean) => {
    nonce.current += 1;
    setReveal({ index, nonce: nonce.current, focus });
  }, []);

  const focusCard = useCallback(
    (index: number, options: { range?: boolean; toggle?: boolean; revealCard?: boolean }) => {
      const candidate = visible[index];
      if (candidate === undefined) return;
      cancelDwell();
      setHoverState(null);
      update((base) => {
        let selected = base.selected;
        let rangeId: string | null;
        let rangeBase: Set<string> | null;
        const dismissed = base.dismissed.has(candidate.id);
        if (options.range) {
          const from = base.rangeId === null ? -1 : visible.findIndex((item) => item.id === base.rangeId);
          const start = from >= 0 ? from : Math.max(0, focusIndex);
          rangeBase = base.rangeBase ?? new Set(base.selected);
          selected = applyRange(rangeBase, visible, start, index, base.dismissed);
          rangeId = base.rangeId ?? visible[start].id;
        } else if (options.toggle && !dismissed) {
          selected = toggled(selected, candidate.id);
          rangeId = candidate.id;
          rangeBase = null;
        } else {
          rangeId = candidate.id;
          rangeBase = null;
        }
        return { ...base, selected, focusId: candidate.id, last: candidate, rangeId, rangeBase };
      });
      if (options.revealCard) doReveal(index, true);
    },
    [visible, update, focusIndex, doReveal, cancelDwell],
  );

  const toggleBand = useCallback(
    (row: Extract<Row, { type: "band" }>) => {
      const ids = rangeIds(visible, row.first, row.last, scoped.dismissed);
      const all = ids.length > 0 && ids.every((id) => scoped.selected.has(id));
      update((base) => ({
        ...base,
        selected: all ? withoutIds(base.selected, ids) : withIds(base.selected, ids),
        rangeBase: null,
      }));
    },
    [visible, scoped.dismissed, scoped.selected, update],
  );

  const dismiss = useCallback(
    (index: number) => {
      const candidate = visible[index];
      if (candidate === undefined) return;
      update((base) => {
        const dismissed = new Set(base.dismissed);
        if (dismissed.delete(candidate.id)) return { ...base, dismissed, rangeBase: null };
        dismissed.add(candidate.id);
        return { ...base, dismissed, selected: withoutIds(base.selected, [candidate.id]), rangeBase: null };
      });
    },
    [visible, update],
  );

  const stepLightbox = useCallback(
    (delta: number) => {
      const next = Math.min(visible.length - 1, Math.max(0, focusIndex + delta));
      focusCard(next, { revealCard: false });
      doReveal(next, false);
    },
    [visible.length, focusIndex, focusCard, doReveal],
  );

  const closeLightbox = useCallback(() => {
    setLightbox(null);
    doReveal(Math.max(0, focusIndex), true);
  }, [focusIndex, doReveal]);

  const latest = useRef({ visible, focusCard, data });
  useEffect(() => {
    latest.current = { visible, focusCard, data };
  });
  const onCardClick = useCallback((index: number, shift: boolean) => {
    latest.current.focusCard(index, shift ? { range: true } : { toggle: true });
  }, []);
  // The dwell starts only on a pointer that really moved, so a scroll under a resting pointer never swaps the inspector.
  const onCardMove = useCallback(
    (index: number, event: React.PointerEvent) => {
      const last = pointer.current;
      if (event.pointerType !== "mouse" || (last !== null && last.x === event.clientX && last.y === event.clientY)) return;
      cancelDwell();
      dwell.current = setTimeout(() => {
        const { visible: cards, data: owner } = latest.current;
        const candidate = cards[index];
        if (owner !== null && candidate !== undefined) setHoverState({ owner, candidate });
      }, HOVER_DWELL_MS);
    },
    [cancelDwell],
  );
  useEffect(() => {
    const record = (event: PointerEvent) => {
      pointer.current = { x: event.clientX, y: event.clientY };
    };
    window.addEventListener("pointermove", record, { passive: true });
    return () => window.removeEventListener("pointermove", record);
  }, []);
  // Tab and programmatic focus land here without changing the selection.
  const onCardFocus = useCallback(
    (index: number) => {
      const id = latest.current.visible[index]?.id;
      if (id === undefined) return;
      cancelDwell();
      setHoverState(null);
      const candidate = latest.current.visible[index];
      update((base) => (base.focusId === id ? base : { ...base, focusId: id, last: candidate, rangeId: id, rangeBase: null }));
    },
    [update, cancelDwell],
  );
  // Leaving a card only cancels a pending dwell. The preview stays until a dwell on another card replaces it.
  const onCardLeave = cancelDwell;
  useEffect(() => cancelDwell, [cancelDwell]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target instanceof HTMLElement ? event.target : document.body;
      if (help) {
        if (event.key === "Escape" || event.key === "?") {
          event.preventDefault();
          setHelp(false);
        }
        return;
      }
      if (lightbox !== null) {
        const handled = ["ArrowLeft", "ArrowRight", " ", "z", "Z", "Escape", "?"];
        if (!handled.includes(event.key)) return;
        event.preventDefault();
        if (event.key === "ArrowLeft") stepLightbox(-1);
        else if (event.key === "ArrowRight") stepLightbox(1);
        else if (event.key === " ") focusCard(focusIndex, { toggle: true });
        else if (event.key === "Escape") closeLightbox();
        else if (event.key === "?") setHelp(true);
        else setLightbox({ zoomed: !lightbox.zoomed });
        return;
      }
      if (target.closest("input, textarea, select, [role=combobox], [contenteditable=true]")) return;
      if (event.key === "?") {
        event.preventDefault();
        setHelp(true);
        return;
      }
      if (event.key === "Escape") {
        update((base) => ({ ...base, selected: new Set(), rangeBase: null }));
        return;
      }
      const onCard = target === document.body || target === gridEl || target.hasAttribute("data-index");
      if (!onCard || visible.length === 0) return;
      const key = event.key;
      const arrow = key === "ArrowLeft" || key === "ArrowRight" || key === "ArrowUp" || key === "ArrowDown";
      if (focusHidden && focusIndex < 0 && !arrow) {
        if ([" ", "Enter", "a", "A", "x", "X"].includes(key)) event.preventDefault();
        return;
      }
      if (arrow && focusHidden && scoped.focusId !== null) {
        event.preventDefault();
        focusCard(nearestVisible(sorted, visible, scoped.focusId), { range: event.shiftKey, revealCard: true });
        return;
      }
      if (key === "ArrowLeft" || key === "ArrowRight" || key === "ArrowUp" || key === "ArrowDown") {
        event.preventDefault();
        const next = moveFocus(rows, visible.length, target === document.body && scoped.focusId === null ? -1 : focusIndex, key as MoveKey);
        focusCard(next, { range: event.shiftKey, revealCard: true });
      } else if (key === " ") {
        event.preventDefault();
        focusCard(focusIndex, { toggle: true, revealCard: true });
      } else if (key === "Enter") {
        event.preventDefault();
        setLightbox({ zoomed: true });
      } else if (key === "a" || key === "A") {
        const band = bandRange(rows, focusIndex);
        if (band !== null) {
          event.preventDefault();
          const row = rows.find((candidate) => candidate.type === "band" && candidate.first === band.first);
          if (row?.type === "band") {
            const ids = rangeIds(visible, row.first, row.last, scoped.dismissed);
            update((base) => ({ ...base, selected: withIds(base.selected, ids) }));
          }
        }
      } else if (key === "x" || key === "X") {
        event.preventDefault();
        dismiss(focusIndex);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [help, lightbox, gridEl, visible, sorted, rows, focusIndex, focusHidden, scoped, update, focusCard, dismiss, stepLightbox, closeLightbox]);

  const startDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const drag = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId) || bodyRef.current === null) return;
    const box = bodyRef.current.getBoundingClientRect();
    setFraction(Math.min(0.6, Math.max(0.2, (box.right - event.clientX) / box.width)));
  };

  const merge = mergeLabel(counts.visible, anchorName);
  const dataReady = data !== null;
  const empty = dataReady && data.candidates.length === 0;
  const filteredAway = dataReady && !empty && visible.length === 0;
  const lightboxCandidate = lightbox !== null && focused !== null ? focused : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="space-y-2 border-b border-line bg-panel px-3 py-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-2">
          <AnchorPicker key={anchorId ?? "none"} anchor={pending} loading={loading} onPick={(person) => chooseAnchor(person.id)} openInitially={anchorId === null} />
          <Segmented
            label="Show"
            value={kind}
            onChange={setKind}
            options={[
              { value: "person", label: "People" },
              { value: "face", label: "Loose", title: "Loose faces" },
              { value: "both", label: "Both" },
            ]}
          />
          <Chip pressed={unnamedOnly} onClick={() => setUnnamedOnly((previous) => !previous)}>
            Unnamed only
          </Chip>
          <Chip pressed={includeHidden} onClick={() => setIncludeHidden((previous) => !previous)}>
            Hidden
          </Chip>
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted">Min faces</span>
            <input
              type="number"
              min={1}
              value={minFaces}
              onChange={(event) => setMinFaces(Math.max(1, Math.floor(Number(event.target.value)) || 1))}
              className="h-8 w-16 rounded border border-line bg-surface px-2 text-sm tabular-nums focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
            />
          </label>
          <label className="flex items-center gap-2 text-sm">
            <span className="text-muted">Sort</span>
            <select
              value={sort}
              onChange={(event) => setSort(event.target.value as SortKey)}
              className="h-8 rounded border border-line bg-surface px-2 text-sm focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
            >
              <option value="distance">Distance</option>
              <option value="faces">Face count</option>
              <option value="date">Date</option>
            </select>
          </label>
          <Segmented
            label="Card size"
            value={density}
            onChange={setDensity}
            options={(Object.keys(DENSITIES) as Density[]).map((value) => ({
              value,
              label: DENSITIES[value].label.charAt(0),
              title: `${DENSITIES[value].label} cards`,
            }))}
          />
          <button
            type="button"
            aria-pressed={inspectorOpen}
            aria-label="Inspector"
            title="Show or hide the inspector"
            onClick={() => setInspectorOpen((previous) => !previous)}
            className={`${chip} ml-auto ${inspectorOpen ? "border-accent bg-raised" : "border-line text-muted hover:bg-raised"}`}
          >
            <PanelIcon />
            <span className="hidden 2xl:inline">Inspector</span>
          </button>
        </div>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
          <div className="flex min-w-[28rem] flex-1">
            <DistanceSlider bounds={bounds} value={sliderValue} bins={bins} onChange={(value) => data && setOverride({ owner: data, value })} />
          </div>
          <p className="text-sm tabular-nums" aria-live="polite">
            <span data-testid="candidate-count" className="font-semibold">
              {dataReady ? plural(visible.length, "candidate", "candidates") : "No candidates yet"}
            </span>
            <span data-testid="selected-count" className="ml-4 font-semibold">
              {number.format(counts.visible.length)} selected
            </span>
            {counts.outOfView > 0 && <span className="text-muted">, {number.format(counts.outOfView)} out of view</span>}
          </p>
          <button
            type="button"
            disabled
            aria-describedby="merge-note"
            title="Merging arrives in a later phase"
            className="h-9 rounded-md bg-accent px-4 text-sm font-semibold text-on-accent disabled:cursor-not-allowed disabled:opacity-45"
          >
            {merge}
          </button>
          <span id="merge-note" className="sr-only">
            Merging arrives in a later phase, so this button stays disabled.
          </span>
        </div>
      </div>

      <div ref={bodyRef} className="flex min-h-0 flex-1">
        <div className="relative min-w-0 flex-1" data-anchor={data?.anchor_id ?? ""}>
          <div className="absolute inset-0">
            {!dataReady && anchorId === null && (
              <div className="flex h-full items-center justify-center p-6 text-center" data-testid="no-anchor">
                <div className="max-w-sm space-y-1">
                  <h2 className="text-lg font-semibold">Choose an anchor person</h2>
                  <p className="text-sm text-muted">Candidates are the people and loose faces that resemble the anchor, closest first.</p>
                </div>
              </div>
            )}
            {!dataReady && anchorId !== null && !error && <SkeletonGrid columns={columns} size={stretched} />}
            {!dataReady && anchorId !== null && error && (
              <div className="flex h-full items-center justify-center p-6">
                <div role="alert" className="max-w-md space-y-3 rounded-lg border border-bad-fg bg-bad-bg p-4 text-sm text-bad-fg" data-testid="candidates-error">
                  <p className="font-semibold">Candidates could not be loaded</p>
                  <p>{error}</p>
                  <button type="button" onClick={retry} className="rounded bg-raised px-3 py-1.5 font-medium text-fg hover:bg-line focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none">
                    Retry
                  </button>
                </div>
              </div>
            )}
            {empty && (
              <div className="flex h-full items-center justify-center p-6 text-center" data-testid="empty">
                <div className="max-w-md space-y-2">
                  <h2 className="text-lg font-semibold">No candidates within {data.cap.toFixed(2)}</h2>
                  <p className="text-sm text-muted">
                    Raise <code className="rounded bg-raised px-1">default_distance_cap</code> in{" "}
                    <a href="#/settings" className="text-accent underline">
                      Settings
                    </a>{" "}
                    to search further out.
                  </p>
                </div>
              </div>
            )}
            {filteredAway && (
              <div className="flex h-full items-center justify-center p-6 text-center" data-testid="filtered-away">
                <div className="max-w-md space-y-2">
                  <h2 className="text-lg font-semibold">No candidate matches the filters</h2>
                  <p className="text-sm text-muted">
                    {number.format(data.candidates.length)} candidates lie within {data.cap.toFixed(2)}. Raise the distance, or relax the chips.
                  </p>
                </div>
              </div>
            )}
            {dataReady && !empty && !filteredAway && (
              <CandidateGrid
                scrollEl={gridEl}
                setScrollEl={setGridEl}
                rows={rows}
                visible={visible}
                density={density}
                columns={columns}
                cardSize={stretched}
                selected={scoped.selected}
                dismissed={scoped.dismissed}
                focusIndex={focusIndex}
                reveal={reveal}
                bandAllSelected={bandAllSelected}
                onCardClick={onCardClick}
                onCardMove={onCardMove}
                onCardLeave={onCardLeave}
                onCardFocus={onCardFocus}
                onBandToggle={toggleBand}
              />
            )}
            {dataReady && loading && (
              <div className="pointer-events-none absolute inset-x-0 top-0 z-10" data-testid="anchor-notice">
                <div className="h-1 overflow-hidden bg-raised" role="progressbar" aria-label="Loading candidates">
                  <div className="indeterminate h-full w-1/3 bg-accent" />
                </div>
                {mismatch && (
                  <p className="mx-3 mt-2 inline-block rounded border border-line bg-panel px-3 py-1 text-sm shadow">
                    Showing results for <strong>{nameOf(anchor)}</strong>, loading <strong>{nameOf(pending)}</strong>
                  </p>
                )}
              </div>
            )}
            {dataReady && error && (
              <div
                role="alert"
                className="absolute inset-x-3 top-3 z-10 flex items-center gap-3 rounded border border-bad-fg bg-bad-bg px-3 py-2 text-sm text-bad-fg"
                data-testid="candidates-error"
              >
                <span className="flex-1">
                  {mismatch ? (
                    <>
                      <strong>{nameOf(pending)}</strong> failed to load, showing <strong>{nameOf(anchor)}</strong>.{" "}
                    </>
                  ) : null}
                  {error}
                </span>
                <button type="button" onClick={retry} className="rounded bg-raised px-2.5 py-1 font-medium text-fg hover:bg-line focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none">
                  Retry
                </button>
              </div>
            )}
          </div>
        </div>
        {inspectorOpen ? (
          <>
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Resize inspector"
              aria-valuemin={20}
              aria-valuemax={60}
              aria-valuenow={Math.round(fraction * 100)}
              tabIndex={0}
              onPointerDown={startDrag}
              onPointerMove={drag}
              onKeyDown={(event) => {
                if (event.key === "ArrowLeft") setFraction((previous) => Math.min(0.6, previous + 0.02));
                else if (event.key === "ArrowRight") setFraction((previous) => Math.max(0.2, previous - 0.02));
                else return;
                event.preventDefault();
              }}
              className="w-1.5 shrink-0 cursor-col-resize bg-line hover:bg-accent focus-visible:bg-accent focus-visible:outline-none"
            />
            <aside aria-label="Inspector" className="shrink-0 overflow-y-auto bg-panel" style={{ width: `${fraction * 100}%` }} data-testid="inspector-panel">
              {resultAnchor !== null && (
                <Inspector candidate={inspected} anchor={anchor} anchorId={resultAnchor} externalUrl={externalUrl} onOpenLightbox={() => setLightbox({ zoomed: true })} />
              )}
              {resultAnchor === null && (
                <p className="p-6 text-center text-sm text-muted" data-testid="inspector-empty">
                  The inspector compares a candidate with the anchor once candidates are shown.
                </p>
              )}
            </aside>
          </>
        ) : null}
      </div>

      {lightboxCandidate && resultAnchor !== null && (
        <Lightbox
          candidate={lightboxCandidate}
          position={focusIndex + 1}
          total={visible.length}
          zoomed={lightbox?.zoomed ?? true}
          selected={scoped.selected.has(lightboxCandidate.id)}
          anchorId={resultAnchor}
          onToggleZoom={() => setLightbox((previous) => (previous === null ? null : { zoomed: !previous.zoomed }))}
          onToggleSelect={() => focusCard(focusIndex, { toggle: true })}
          onStep={stepLightbox}
          onClose={closeLightbox}
        />
      )}
      {help && <ShortcutHelp onClose={() => setHelp(false)} />}
    </div>
  );
}

export default function Workbench({ status }: { status: Status | null }) {
  const store = useStore();
  const ready = store.data?.state === "ready";
  useEffect(() => {
    if (ready) clearJsonCache();
  }, [ready]);
  if (!ready) {
    return (
      <StorePanel
        store={store.data}
        fetchError={store.error}
        expectedFaces={status?.database.counts.faces ?? null}
        onRetry={store.refresh}
      />
    );
  }
  return <Ready status={status} />;
}

