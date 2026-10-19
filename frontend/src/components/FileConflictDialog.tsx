import { useEffect } from "react";

export type FileConflictChoice = "replace" | "keep-both" | "cancel";

/** Asks what to do when a dropped file's name already exists in the entry. */
export function FileConflictDialog({
  filename,
  onChoose,
}: {
  filename: string;
  onChoose: (choice: FileConflictChoice) => void;
}) {
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === "Escape") onChoose("cancel");
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [onChoose]);

  const button =
    "rounded border px-3 py-1.5 text-sm border-slate-300 dark:border-slate-700 text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800";

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      onClick={(e) => {
        if (e.target === e.currentTarget) onChoose("cancel");
      }}
    >
      <div className="w-full max-w-md rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-xl">
        <div className="px-4 py-3">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">File already exists</h2>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
            <span className="font-medium break-all">{filename}</span> already exists in this entry. Replace it
            everywhere it&apos;s used, or keep both (the new file gets a different name)?
          </p>
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-200 dark:border-slate-800 px-4 py-3">
          <button className={button} onClick={() => onChoose("cancel")}>
            Cancel
          </button>
          {/* Default focus on the non-destructive choice */}
          <button autoFocus className={button} onClick={() => onChoose("keep-both")}>
            Keep both
          </button>
          <button
            className="rounded px-3 py-1.5 text-sm bg-blue-600 text-white hover:bg-blue-700"
            onClick={() => onChoose("replace")}
          >
            Replace
          </button>
        </div>
      </div>
    </div>
  );
}
