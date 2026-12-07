import { useState } from "react";
import { assetUrl, faceUrl, immichLink } from "./api";
import { WarnIcon } from "./icons";
import { useJson, useSize } from "./hooks";
import { boxRect, fitRect, isNamed } from "./logic";
import type { AssetFaces, Candidate, Person, PersonFaces } from "./types";

const number = new Intl.NumberFormat("en-US");
const plural = (count: number) => `${number.format(count)} ${count === 1 ? "face" : "faces"}`;
const dateFormat = new Intl.DateTimeFormat("en-US", { dateStyle: "medium" });

function Label({ children }: { children: string }) {
  return <h3 className="mb-1.5 text-[11px] font-semibold tracking-wide text-muted uppercase">{children}</h3>;
}

function FaceTile({ id, caption, size }: { id: string | null; caption: string; size: 160 | 320 }) {
  return (
    <figure className="w-40 shrink-0">
      <div className="aspect-square w-full overflow-hidden rounded-md bg-raised ring-1 ring-line">
        {id !== null && <img src={faceUrl(id, size)} alt={caption} className="h-full w-full object-cover" />}
      </div>
      <figcaption className="mt-1 truncate text-center text-xs text-muted">{caption}</figcaption>
    </figure>
  );
}

function Strip({ title, faces, empty }: { title: string; faces: PersonFaces | null; empty: string }) {
  return (
    <section aria-label={title}>
      <Label>{title}</Label>
      <div className="flex h-14 gap-1.5 overflow-hidden">
        {faces === null && Array.from({ length: 6 }, (_, index) => <div key={index} className="skeleton aspect-square h-14 shrink-0 rounded" />)}
        {faces?.faces.map((face) => (
          <img
            key={face.id}
            src={faceUrl(face.id, 160)}
            alt=""
            title={dateFormat.format(new Date(face.photo_date))}
            className="aspect-square h-14 shrink-0 rounded object-cover ring-1 ring-line"
          />
        ))}
        {faces !== null && faces.faces.length === 0 && <p className="self-center text-xs text-muted">{empty}</p>}
      </div>
    </section>
  );
}

interface PhotoProps {
  candidate: Candidate;
  anchorId: string;
  faces: AssetFaces | null;
  onOpen: () => void;
}

// The frame has a fixed ratio, so the photo loading never moves what is below it.
function SourcePhoto({ candidate, anchorId, faces, onOpen }: PhotoProps) {
  const [frame, setFrame] = useState<HTMLDivElement | null>(null);
  const size = useSize(frame);
  const reference = faces?.faces[0];
  const shown = reference ? fitRect(size.width, size.height, reference.image_width, reference.image_height) : null;
  return (
    <div>
      <div ref={setFrame} className="relative aspect-3/2 w-full overflow-hidden rounded-md bg-black ring-1 ring-line" data-testid="photo-frame">
        <img src={assetUrl(candidate.best_face.asset_id)} alt="Source photo" className="h-full w-full object-contain" draggable={false} />
        {faces && reference && shown && (
          <div className="absolute inset-0" data-testid="photo-boxes">
            {faces.faces.map((face) => {
              const rect = boxRect(face.box, face.image_width, face.image_height, shown);
              const target = face.id === candidate.best_face.id;
              const isAnchor = face.person_id === anchorId;
              const label = [isAnchor ? "Anchor" : null, face.name || (face.person_id === null ? "Loose" : "Unnamed")]
                .filter((part) => part !== null)
                .join(": ");
              return (
                <div
                  key={face.id}
                  data-testid="face-box"
                  data-face-id={face.id}
                  data-target={target}
                  className={`absolute ${target ? "border-[3px] border-solid border-yellow-300" : "border-2 border-dashed border-white/90"}`}
                  style={{ left: rect.x, top: rect.y, width: rect.w, height: rect.h }}
                >
                  <span className="absolute bottom-full left-[-2px] max-w-40 truncate rounded-sm bg-black/80 px-1 text-[10px] leading-4 font-semibold whitespace-nowrap text-white">
                    {label}
                  </span>
                </div>
              );
            })}
          </div>
        )}
        <button
          type="button"
          onClick={onOpen}
          className="absolute right-2 bottom-2 rounded bg-black/75 px-2 py-1 text-xs font-medium text-white hover:bg-black focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
        >
          Open photo (Enter)
        </button>
      </div>
    </div>
  );
}

interface Props {
  candidate: Candidate | null;
  anchor: Person | null;
  anchorId: string;
  externalUrl: string | null;
  onOpenLightbox: () => void;
}

export default function Inspector({ candidate, anchor, anchorId, externalUrl, onOpenLightbox }: Props) {
  const assetId = candidate?.best_face.asset_id;
  const near = candidate ? encodeURIComponent(candidate.photo_date) : "";
  const asset = useJson<AssetFaces>(assetId ? `/api/assets/${encodeURIComponent(assetId)}/faces` : null);
  const own = useJson<PersonFaces>(
    candidate?.kind === "person" && candidate.person_id ? `/api/people/${encodeURIComponent(candidate.person_id)}/faces?near=${near}&limit=12` : null,
  );
  const anchors = useJson<PersonFaces>(candidate ? `/api/people/${encodeURIComponent(anchorId)}/faces?near=${near}&limit=12` : null);

  if (candidate === null) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-center text-sm text-muted" data-testid="inspector-empty">
        Focus a card, or rest the pointer on one, to compare it with the anchor.
      </div>
    );
  }

  const personLink = candidate.person_id ? immichLink(externalUrl, `/people/${candidate.person_id}`) : null;
  const photoLink = immichLink(externalUrl, `/photos/${candidate.best_face.asset_id}`);
  const anchorLink = immichLink(externalUrl, `/people/${anchorId}`);
  const name = candidate.kind === "face" ? "Loose face" : isNamed(candidate) ? (candidate.name ?? "") : "Unnamed person";

  return (
    <div className="space-y-4 p-4" data-testid="inspector" data-candidate={candidate.id}>
      <section aria-label="Compare">
        <Label>Compare</Label>
        <div className="flex gap-3">
          <FaceTile id={candidate.best_face.id} caption={name} size={320} />
          <FaceTile id={candidate.anchor_face_id} caption={`Matched ${anchor?.name || "anchor"} face`} size={320} />
          <p className="flex min-w-0 flex-1 flex-col justify-center">
            <span className="text-3xl font-semibold tabular-nums" data-testid="inspector-distance">
              {candidate.best_distance.toFixed(2)}
            </span>
            <span className="text-xs text-muted">cosine distance, best of {plural(candidate.in_cap_count)} in range</span>
          </p>
        </div>
        {candidate.co_occurrence > 0 && (
          <p className="mt-2 flex items-start gap-2 rounded border border-warn-fg bg-warn-bg p-2 text-xs text-warn-fg" role="note">
            <WarnIcon className="mt-0.5 shrink-0" />
            <span>
              Appears in {candidate.co_occurrence} {candidate.co_occurrence === 1 ? "photo" : "photos"} together with the anchor, which usually means a
              different person.
            </span>
          </p>
        )}
      </section>
      <section aria-label="Source photo">
        <Label>Source photo</Label>
        <SourcePhoto candidate={candidate} anchorId={anchorId} faces={asset.data} onOpen={onOpenLightbox} />
        <p className="mt-1.5 text-xs text-muted">
          {dateFormat.format(new Date(candidate.photo_date))}, {candidate.face_count} {candidate.face_count === 1 ? "face" : "faces"}
          {candidate.is_hidden ? ", hidden in Immich" : ""}
          {asset.error !== null ? `. Faces could not be loaded: ${asset.error}` : ""}
        </p>
      </section>
      {candidate.kind === "person" && <Strip title="Other faces of this candidate" faces={own.data} empty="No other faces." />}
      <Strip title="Anchor faces nearest in date" faces={anchors.data} empty="No faces." />
      {(personLink || photoLink || anchorLink) && (
        <nav aria-label="Open in Immich" className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line pt-3 text-sm">
          {personLink && (
            <a href={personLink} target="_blank" rel="noreferrer" className="text-accent underline">
              Open candidate in Immich
            </a>
          )}
          {photoLink && (
            <a href={photoLink} target="_blank" rel="noreferrer" className="text-accent underline">
              Open photo in Immich
            </a>
          )}
          {anchorLink && (
            <a href={anchorLink} target="_blank" rel="noreferrer" className="text-accent underline">
              Open anchor in Immich
            </a>
          )}
        </nav>
      )}
    </div>
  );
}
