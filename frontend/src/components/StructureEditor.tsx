import { useEffect, useRef, useState } from "react";
import { MolsketchEditor, configurePdfWorker, importKet, renderSvg } from "molsketch-cljs";
import "molsketch-cljs/style.css";
import { clearStructureDraft, readStructureDraft, writeStructureDraft } from "../lib/structureDraft";

if (import.meta.env.PROD) configurePdfWorker(import.meta.env.MOLSKETCH_PDF_WORKER);

type Props = {
  drawing: string;
  ket: string;
  svgPreview: string;
  draftKey?: string;
  onSave: (drawing: string, svg: string) => boolean;
  onClose: () => void;
};

// Some historical snapshots retained only the SVG, including its editable source.
function embeddedDrawing(svg: string) {
  const xml = new DOMParser().parseFromString(svg, "image/svg+xml");
  return xml.querySelector("svg > metadata#molsketch")?.textContent ?? "";
}

function loadDrawing(drawing: string, ket: string, svg: string) {
  if (!drawing && !ket && !svg) return { document: undefined, error: "" };
  try {
    const document = drawing || (ket ? importKet(ket) : embeddedDrawing(svg));
    // An unreadable initial document otherwise mounts as an editable blank canvas.
    if (document && renderSvg(document)) return { document, error: "" };
  } catch {
    // Preserve the stored source and preview even if the editor cannot read them.
  }
  return { document: undefined, error: "This drawing could not be opened. The original is still saved in the entry." };
}

export default function StructureEditor({ drawing, ket, svgPreview, draftKey, onSave, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const source = drawing || ket || svgPreview;
  const [initial] = useState(() => {
    const recovered = readStructureDraft(draftKey);
    if (recovered && recovered.document !== drawing) {
      return { ...recovered, error: "", recovered: true, retained: undefined };
    }
    return { ...loadDrawing(drawing, ket, svgPreview), source, recovered: false, retained: recovered };
  });
  const stale = initial.source !== source;
  const [error, setError] = useState(initial.error);
  const [draftUnavailable, setDraftUnavailable] = useState(false);
  const draft = useRef(initial.document);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    element?.querySelector<SVGSVGElement>('svg[role="application"]')?.focus({ preventScroll: true });
    return () => element?.close();
  }, []);

  useEffect(() => {
    if (!draftUnavailable) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "You have unsaved drawing changes.";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [draftUnavailable]);

  function clearEdits() {
    if (!draftKey) return;
    // An earlier Save to entry can still be waiting for the notebook to save.
    if (initial.retained) writeStructureDraft(draftKey, initial.retained);
    else clearStructureDraft(draftKey);
  }

  function change(document: string) {
    draft.current = document;
    if (!draftKey) return;
    if (document === drawing && !stale) {
      clearEdits();
      setDraftUnavailable(false);
    } else {
      setDraftUnavailable(!writeStructureDraft(draftKey, { source: initial.source, document }));
    }
  }

  function discard() {
    clearEdits();
    onClose();
  }

  function save() {
    const document = draft.current;
    if (!document || document === drawing) {
      discard();
      return;
    }
    try {
      const svg = renderSvg(document);
      if (!onSave(svg ? document : "", svg)) {
        setError("The saved drawing changed. You can export this draft from File.");
      }
    } catch {
      setError("Could not save this drawing. The editor is still open.");
    }
  }

  return (
    <dialog
      ref={dialog}
      aria-label="Edit chemical structure"
      onCancel={(event) => event.preventDefault()}
      className="m-auto h-[90dvh] w-[94vw] max-w-none overflow-hidden rounded-lg bg-white text-slate-900 shadow-xl backdrop:bg-black/50"
    >
      <div className="flex h-full flex-col">
        <div className="flex shrink-0 items-center justify-end gap-2 border-b border-slate-200 px-4 py-2">
          <button type="button" onClick={discard} className="rounded px-3 py-1 text-sm hover:bg-slate-100">
            {initial.recovered ? "Discard draft" : "Cancel"}
          </button>
          <button type="button" onClick={save} disabled={Boolean(initial.error) || stale} className="rounded bg-blue-600 px-3 py-1 text-sm text-white disabled:opacity-50">Save to entry</button>
        </div>
        {error && <p role="alert" className="px-4 py-2 text-sm text-red-800">{error}</p>}
        {initial.recovered && (
          <p role="status" className="px-4 py-2 text-sm text-slate-700">
            {stale ? "The saved drawing changed. You can export this draft from File." : "Recovered drawing draft"}
          </p>
        )}
        {draftUnavailable && (
          <p role="alert" className="px-4 py-2 text-sm text-red-800">
            This tab could not keep the draft. Save to entry or export before refreshing.
          </p>
        )}
        {!initial.error && (
          <div className="min-h-0 flex-1">
            <MolsketchEditor
              initialDocument={initial.document}
              onChange={change}
            />
          </div>
        )}
      </div>
    </dialog>
  );
}
