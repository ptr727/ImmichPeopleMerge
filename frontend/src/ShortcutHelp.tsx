import { useEffect, useRef } from "react";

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

export default function ShortcutHelp({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const opener = document.activeElement;
    dialog.current?.focus();
    return () => {
      if (opener instanceof HTMLElement) opener.focus({ preventScroll: true });
    };
  }, []);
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
        <table className="w-full text-sm">
          <tbody>
            {keys.map(([key, action]) => (
              <tr key={key} className="border-t border-line">
                <th scope="row" className="w-56 py-1.5 pr-3 text-left align-top font-medium">
                  <kbd className="rounded border border-line bg-surface px-1.5 py-0.5 font-mono text-xs">{key}</kbd>
                </th>
                <td className="py-1.5 text-muted">{action}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-3 text-xs text-muted">Merging, and its M shortcut, arrives in a later phase.</p>
      </div>
    </div>
  );
}
