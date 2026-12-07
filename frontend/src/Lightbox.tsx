import { useEffect, useRef, useState } from "react";
import { assetUrl } from "./api";
import { CheckIcon } from "./icons";
import { useJson, useSize } from "./hooks";
import { boxRect, fitRect, isNamed, zoomTransform } from "./logic";
import type { AssetFaces, Candidate } from "./types";

interface Props {
  candidate: Candidate;
  position: number;
  total: number;
  zoomed: boolean;
  selected: boolean;
  anchorId: string;
  onToggleZoom: () => void;
  onToggleSelect: () => void;
  onStep: (delta: number) => void;
  onClose: () => void;
}

export default function Lightbox({ candidate, position, total, zoomed, selected, anchorId, onToggleZoom, onToggleSelect, onStep, onClose }: Props) {
  const [stage, setStage] = useState<HTMLDivElement | null>(null);
  const dialog = useRef<HTMLDivElement>(null);
  const size = useSize(stage);
  const faces = useJson<AssetFaces>(`/api/assets/${encodeURIComponent(candidate.best_face.asset_id)}/faces`).data;
  const reference = faces?.faces[0];
  const shown = reference ? fitRect(size.width, size.height, reference.image_width, reference.image_height) : null;
  const target = faces?.faces.find((face) => face.id === candidate.best_face.id);
  const faceRect = target && shown ? boxRect(target.box, target.image_width, target.image_height, shown) : null;
  const transform = zoomed && shown && faceRect ? zoomTransform(size, shown, faceRect) : { scale: 1, x: 0, y: 0 };

  useEffect(() => {
    const opener = document.activeElement;
    dialog.current?.focus();
    return () => {
      if (opener instanceof HTMLElement) opener.focus({ preventScroll: true });
    };
  }, []);

  const name = candidate.kind === "face" ? "Loose face" : isNamed(candidate) ? (candidate.name ?? "") : "Unnamed person";
  const button =
    "rounded bg-white/15 px-3 py-1.5 text-sm font-medium text-white hover:bg-white/25 focus-visible:ring-2 focus-visible:ring-white focus-visible:outline-none";

  return (
    <div ref={dialog} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Photo viewer" className="fixed inset-0 z-40 flex flex-col bg-black text-white outline-none" data-testid="lightbox">
      <div className="flex items-center gap-3 px-4 py-2">
        <p className="min-w-0 flex-1 truncate text-sm">
          <span className="font-semibold tabular-nums">{candidate.best_distance.toFixed(2)}</span>
          <span className="mx-2 text-white/60">{name}</span>
          <span className="text-white/60 tabular-nums">
            {position} of {total}
          </span>
        </p>
        <button type="button" onClick={onToggleSelect} aria-pressed={selected} className={`${button} flex items-center gap-1.5`}>
          {selected && <CheckIcon />}
          {selected ? "Selected" : "Select"} (Space)
        </button>
        <button type="button" onClick={onToggleZoom} aria-pressed={zoomed} className={button}>
          {zoomed ? "Show whole photo" : "Zoom to face"} (Z)
        </button>
        <button type="button" onClick={onClose} className={button}>
          Close (Esc)
        </button>
      </div>
      <div ref={setStage} className="relative min-h-0 flex-1 overflow-hidden" data-testid="lightbox-stage">
        <img
          src={assetUrl(candidate.best_face.asset_id)}
          alt="Source photo"
          draggable={false}
          data-testid="lightbox-photo"
          data-zoomed={zoomed}
          className="absolute max-w-none motion-safe:transition-transform motion-safe:duration-200"
          style={{
            left: shown?.x ?? 0,
            top: shown?.y ?? 0,
            width: shown?.w ?? "100%",
            height: shown?.h ?? "100%",
            objectFit: "contain",
            transformOrigin: "0 0",
            transform: `translate(${transform.x}px, ${transform.y}px) scale(${transform.scale})`,
          }}
        />
        {shown && faces && (
          <div
            className="absolute motion-safe:transition-transform motion-safe:duration-200"
            style={{
              left: shown.x,
              top: shown.y,
              width: shown.w,
              height: shown.h,
              transformOrigin: "0 0",
              transform: `translate(${transform.x}px, ${transform.y}px) scale(${transform.scale})`,
              ["--s" as string]: transform.scale,
            }}
          >
            {faces.faces.map((face) => {
              const rect = boxRect(face.box, face.image_width, face.image_height, { x: 0, y: 0, w: shown.w, h: shown.h });
              const isTarget = face.id === candidate.best_face.id;
              const label = [face.person_id === anchorId ? "Anchor" : null, face.name || (face.person_id === null ? "Loose" : "Unnamed")]
                .filter((part) => part !== null)
                .join(": ");
              return (
                <div
                  key={face.id}
                  className={`absolute border-solid ${isTarget ? "border-yellow-300" : "border-white/80"}`}
                  style={{ left: rect.x, top: rect.y, width: rect.w, height: rect.h, borderWidth: `calc(${isTarget ? 3 : 2}px / var(--s))` }}
                >
                  <span
                    className="absolute bottom-full left-0 origin-bottom-left rounded-sm bg-black/80 px-1 text-[11px] leading-4 font-semibold whitespace-nowrap text-white"
                    style={{ transform: "scale(calc(1 / var(--s)))" }}
                  >
                    {label}
                  </span>
                </div>
              );
            })}
          </div>
        )}
        <button
          type="button"
          aria-label="Previous candidate (Left arrow)"
          onClick={() => onStep(-1)}
          disabled={position <= 1}
          className={`${button} absolute top-1/2 left-3 -translate-y-1/2 disabled:opacity-30`}
        >
          Prev
        </button>
        <button
          type="button"
          aria-label="Next candidate (Right arrow)"
          onClick={() => onStep(1)}
          disabled={position >= total}
          className={`${button} absolute top-1/2 right-3 -translate-y-1/2 disabled:opacity-30`}
        >
          Next
        </button>
      </div>
    </div>
  );
}
