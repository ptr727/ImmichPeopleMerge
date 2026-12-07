import { useRef } from "react";
import { useFocusTrap } from "./hooks";

const browserKeys: [string, string][] = [
  ["Arrows", "Move focus between people"],
  ["Enter", "Add faces: open the workbench with every candidate"],
  ["U", "Tag unknown faces: open it with Unnamed only on"],
  ["/", "Focus the search box"],
  ["?", "Show this help"],
];

const keys: [string, string][] = [
  ["Arrows", "Move focus"],
  ["Space", "Toggle selection"],
  ["Shift + arrows or click", "Select a range"],
  ["A", "Select the focused band"],
  ["X", "Dismiss, or restore a dismissed card"],
  ["Enter", "Open the photo viewer"],
  ["Z", "In the viewer, toggle between face and whole photo"],
  ["Left, Right", "In the viewer, step through candidates"],
  ["Esc", "Close the viewer or this help, else clear the selection"],
  ["?", "Show this help"],
];

function KeyTable({ title, rows }: { title: string; rows: [string, string][] }) {
  return (
    <table className="w-full text-sm" aria-label={title}>
      <tbody>
        {rows.map(([key, action]) => (
          <tr key={key} className="border-t border-line">
            <th scope="row" className="w-56 py-1.5 pr-3 text-left align-top font-medium">
              <kbd className="rounded border border-line bg-surface px-1.5 py-0.5 font-mono text-xs">{key}</kbd>
            </th>
            <td className="py-1.5 text-muted">{action}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function ShortcutHelp({ onClose, browser = false }: { onClose: () => void; browser?: boolean }) {
  const dialog = useRef<HTMLDivElement>(null);
  useFocusTrap(dialog);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-6" onClick={onClose}>
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="shortcut-title"
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className="w-full max-w-lg rounded-lg border border-line bg-panel p-5 shadow-2xl outline-none"
      >
        <div className="mb-3 flex items-center justify-between">
          <h2 id="shortcut-title" className="text-lg font-semibold">
            Keyboard shortcuts
          </h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded bg-raised px-2.5 py-1 text-sm font-medium hover:bg-line focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
          >
            Close
          </button>
        </div>
        <KeyTable title={browser ? "People browser" : "Workbench"} rows={browser ? browserKeys : keys} />
        {!browser && <p className="mt-3 text-xs text-muted">Merging, and its M shortcut, arrives in a later phase.</p>}
        {browser && <p className="mt-3 text-xs text-muted">Change person in the workbench header comes back here, to the same place.</p>}
      </div>
    </div>
  );
}
