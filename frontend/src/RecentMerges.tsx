import { useEffect, useState } from "react";
import { getJson, isAbort, messageOf } from "./api";
import { useJson } from "./hooks";
import MergeDialog from "./MergeDialog";
import { outcomeLabel, shortId, toneOf } from "./merge";
import { Card } from "./ui";
import type { Candidate, MergeRun, Person } from "./types";

const number = new Intl.NumberFormat("en-US");
const NO_LOOKUP: ReadonlyMap<string, Candidate> = new Map();

function Anchor({ id }: { id: string }) {
  const person = useJson<Person>(`/api/people/${encodeURIComponent(id)}`).data;
  return <span title={id}>{person ? person.name || "Unnamed" : shortId(id)}</span>;
}

export function counts(run: MergeRun): string {
  const { done, totals } = run;
  const faces = totals.faces > 0 ? `, ${number.format(done.faces_assigned)} of ${number.format(totals.faces)} faces` : "";
  return `${number.format(done.people_merged)} of ${number.format(totals.people)} people${faces}`;
}

// The newest journal rows, each opening its report read-only.
export default function RecentMerges() {
  const [runs, setRuns] = useState<MergeRun[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<MergeRun | null>(null);
  const [opening, setOpening] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getJson<MergeRun[]>("/api/merges?limit=10", controller.signal).then(setRuns, (failure: unknown) => {
      if (!isAbort(failure)) setError(messageOf(failure));
    });
    return () => controller.abort();
  }, []);

  // The listing leaves out each person's recorded name and face, so the run is read whole before its report opens.
  const show = (run: MergeRun) => {
    setOpening(run.run_id);
    setError(null);
    getJson<MergeRun>(`/api/merge/${encodeURIComponent(run.run_id)}`).then(
      (full) => {
        setOpening(null);
        setOpen(full);
      },
      (failure: unknown) => {
        setOpening(null);
        setError(messageOf(failure));
      },
    );
  };

  return (
    <div className="md:col-span-2">
      <Card title="Recent merges">
        {error !== null && <p role="alert" className="text-bad-fg">{error}</p>}
        {runs !== null && runs.length === 0 && <p className="text-muted">No merge has run yet.</p>}
        {runs !== null && runs.length > 0 && (
          <ul className="divide-y divide-line" data-testid="recent-merges">
            {runs.map((run) => (
              <li key={run.run_id}>
                <button
                  type="button"
                  onClick={() => show(run)}
                  disabled={opening !== null}
                  className="flex w-full flex-wrap items-center gap-x-4 gap-y-1 rounded px-2 py-2 text-left hover:bg-raised focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
                >
                  <time dateTime={run.started_at} className="w-44 shrink-0 tabular-nums">
                    {new Date(run.started_at).toLocaleString()}
                  </time>
                  <span className="min-w-0 flex-1 truncate font-medium">
                    <Anchor id={run.anchor_id} />
                  </span>
                  <span className="text-muted">{run.mode === "dry_run" ? "Dry run" : run.mode === "live" ? "Live" : "Unknown mode"}</span>
                  <span className={toneOf(run) === "good" ? "text-ok-fg" : "text-warn-fg"}>{outcomeLabel(run)}</span>
                  <span className="text-muted tabular-nums">{counts(run)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </Card>
      {open !== null && <MergeDialog confirm={null} initialRun={open} readOnly lookup={NO_LOOKUP} onClose={() => setOpen(null)} />}
    </div>
  );
}
