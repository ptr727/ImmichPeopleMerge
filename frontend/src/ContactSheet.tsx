import { useVirtualizer } from "@tanstack/react-virtual";
import { useState } from "react";
import { faceUrl } from "./api";
import CandidateMarks from "./CandidateMarks";
import { useSize } from "./hooks";
import { candidateLabel } from "./merge";
import type { Candidate } from "./types";

const TILE = 84;
const GAP = 6;

// One tile per selected candidate, virtualized so thousands of them stay smooth.
export default function ContactSheet({ candidates }: { candidates: readonly Candidate[] }) {
  const [scroller, setScroller] = useState<HTMLDivElement | null>(null);
  const { width } = useSize(scroller);
  const columns = Math.max(1, Math.floor((width - GAP) / (TILE + GAP)));
  const rowCount = Math.ceil(candidates.length / columns);
  // eslint-disable-next-line react-hooks/incompatible-library
  const virtualizer = useVirtualizer({ count: rowCount, getScrollElement: () => scroller, estimateSize: () => TILE + GAP, overscan: 3 });
  return (
    <div ref={setScroller} data-testid="contact-sheet" data-count={candidates.length} className="h-52 overflow-y-auto rounded border border-line bg-surface">
      <div className="relative" style={{ height: virtualizer.getTotalSize() }}>
        {virtualizer.getVirtualItems().map((row) => (
          <div key={row.key} className="absolute left-0 flex" style={{ top: row.start, height: TILE, gap: GAP, paddingLeft: GAP }}>
            {candidates.slice(row.index * columns, (row.index + 1) * columns).map((candidate) => (
              <div key={candidate.id} data-testid="sheet-tile" className="relative shrink-0 overflow-hidden rounded bg-raised ring-1 ring-line" style={{ width: TILE, height: TILE }}>
                <img src={faceUrl(candidate.best_face.id, 160)} alt={candidateLabel(candidate)} width={TILE} height={TILE} decoding="async" draggable={false} className="block h-full w-full object-cover" />
                <span className="absolute top-0.5 right-0.5">
                  <CandidateMarks candidate={candidate} />
                </span>
                {candidate.kind === "person" && (
                  <span className="absolute bottom-0 left-0 rounded-tr bg-black/75 px-1 text-[11px] leading-4 font-semibold text-white tabular-nums">
                    {candidate.face_count} {candidate.face_count === 1 ? "face" : "faces"}
                  </span>
                )}
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
