import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import {
  BlockNoteSchema,
  defaultBlockSpecs,
  createHeadingBlockSpec,
  type PartialBlock,
} from "@blocknote/core";
import {
  useCreateBlockNote,
  SuggestionMenuController,
  getDefaultReactSlashMenuItems,
  FormattingToolbarController,
  FormattingToolbar,
  getFormattingToolbarItems,
  FileCaptionButton,
  FileDeleteButton,
  FileRenameButton,
  FilePreviewButton,
  TextAlignButton,
  useBlockNoteEditor,
  useEditorState,
} from "@blocknote/react";
import type { BlockSchema, InlineContentSchema, StyleSchema } from "@blocknote/core";
import { BlockNoteView } from "@blocknote/mantine";
import { flip, offset, shift, size } from "@floating-ui/react";
import { FlaskConical, GitCommitHorizontal } from "lucide-react";
import { ChemStructureBlock } from "../lib/chemBlock";
import { clearStructureDraft } from "../lib/structureDraft";
import {
  ChemReplaceButton,
  ChemDownloadButton,
  ChemAttachmentButton,
} from "../lib/chemToolbar";
const StructureEditor = lazy(() => import("./StructureEditor"));

// ── Custom formatting toolbar ─────────────────────────────────────────
// Shows chem-specific buttons when a chemStructure block is selected,
// otherwise falls back to the default button set.

const CustomFormattingToolbar = () => {
  const editor = useBlockNoteEditor<BlockSchema, InlineContentSchema, StyleSchema>();
  const isChemSelected = useEditorState({
    editor,
    selector: ({ editor }) => {
      const blocks = editor.getSelection()?.blocks || [
        editor.getTextCursorPosition().block,
      ];
      return blocks.length === 1 && blocks[0].type === "chemStructure";
    },
  });

  if (isChemSelected) {
    return (
      <FormattingToolbar>
        <FileCaptionButton key="caption" />
        <ChemReplaceButton key="replace" />
        <FileRenameButton key="rename" />
        <FileDeleteButton key="delete" />
        <ChemDownloadButton key="download" />
        <ChemAttachmentButton key="attachment" />
        <FilePreviewButton key="preview" />
        <TextAlignButton textAlignment="left" key="alignLeft" />
        <TextAlignButton textAlignment="center" key="alignCenter" />
        <TextAlignButton textAlignment="right" key="alignRight" />
      </FormattingToolbar>
    );
  }

  // Default toolbar for text / image / file blocks — use the full built-in set
  return <FormattingToolbar>{getFormattingToolbarItems()}</FormattingToolbar>;
};

// ── Custom schema with chem block ─────────────────────────────────────
const schema = BlockNoteSchema.create({
  blockSpecs: {
    ...defaultBlockSpecs,
    // Override heading to exclude H1 (the entry title serves as H1)
    heading: createHeadingBlockSpec({ levels: [2, 3], defaultLevel: 2 }),
    chemStructure: ChemStructureBlock(),
  },
});

type SavePayload = {
  title: string;
  content_blocks: Array<Record<string, unknown>>;
  checkpoint: boolean;
  /** Server version this editor's content is based on (optimistic concurrency). */
  expected_version?: number;
};

/** Server state after a successful save; becomes the base for the next save. */
export type SaveResult = { version: number; updated_at: string };

export type ConflictResolutionPayload = {
  choice: "mine" | "theirs";
  title: string;
  content_blocks: Array<Record<string, unknown>>;
  /** The shared ancestor this editor and the other one diverged from. */
  base_version?: number;
  base_content_blocks: Array<Record<string, unknown>>;
  base_at?: string;
};

export type SealPayload = {
  title?: string;
  content_blocks?: Array<Record<string, unknown>>;
  expected_version?: number;
};

export type AttachmentDropData = {
  attachmentId: string;
  filename: string;
  mimeType: string;
  altKey: boolean;
};

type EntryEditorFormProps = {
  initialTitle?: string;
  initialContent?: Array<Record<string, unknown>>;
  /** Server version of initialContent. Sent with saves so stale edits get a 409
   *  instead of overwriting newer content. */
  initialVersion?: number;
  /** Server updated_at of initialContent (when the shared ancestor was written). */
  initialUpdatedAt?: string;
  isSaving?: boolean;
  readOnly?: boolean;
  suspendAutoSave?: boolean;
  /** Set when a newer server version conflicts with unsaved local edits. */
  conflictVersion?: number | null;
  /** Resolve a conflict; the losing version is kept as a revision server-side.
   *  The caller is expected to reload the editor afterwards. */
  onResolveConflict?: (payload: ConflictResolutionPayload) => Promise<void>;
  /** Record the current state as a revision when an edited entry is left
   *  (editor unmount) or the tab is closed (keepalive). Content is included
   *  only if there are unsaved changes. Errors are swallowed by the caller. */
  onSeal?: (payload: SealPayload, opts: { keepalive: boolean }) => Promise<void>;
  banner?: React.ReactNode;
  /** Must reject if the save did not reach the server — the editor then keeps
   *  the changes marked unsaved and shows an error. Resolves with the new
   *  server version, which becomes the base for the next save. */
  onSave: (payload: SavePayload) => Promise<SaveResult | void>;
  onDirtyChange?: (dirty: boolean) => void;
  /** localStorage key for crash/failure-safe drafts of unsaved changes. */
  draftKey?: string;
  uploadFile?: (file: File) => Promise<string>;
  onAttachmentDrop?: (data: AttachmentDropData) => Promise<string>;
  /** Called when user right-clicks a structure and picks "Save to notebook" */
  onExportSvgAttachment?: (svgBlob: Blob, filename: string) => void;
};

const AUTO_SAVE_DELAY = 2000; // ms
const DRAFT_DELAY = 300; // ms

// ── Local drafts ──────────────────────────────────────────────────────
// Unsaved changes are mirrored to localStorage and only cleared once the
// server has confirmed a save of exactly that content. A failed save, a
// reload, a crash or a closed tab therefore never loses work.

type Draft = {
  title: string;
  content_blocks: Array<Record<string, unknown>>;
  savedAt: number;
};

function readDraft(key: string): Draft | null {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as Draft) : null;
  } catch {
    return null;
  }
}

function writeDraft(key: string, draft: Draft): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(draft));
    return true;
  } catch {
    return false; // quota exceeded / storage disabled
  }
}

function clearDraft(key: string) {
  try {
    localStorage.removeItem(key);
  } catch {
    // ignore
  }
}

function describeSaveError(err: unknown): string {
  const e = err as { response?: { status?: number }; message?: string };
  if (e?.response?.status) return `server responded ${e.response.status}`;
  if (e?.message) return e.message;
  return "unknown error";
}

type StructureDraft = { blockId: string; drawing: string; ket: string; svgPreview: string; draftKey?: string };

/** Read the current theme from the .dark class on <html> (Tailwind convention). */
function useDarkMode(): boolean {
  const [dark, setDark] = useState(
    () => document.documentElement.classList.contains("dark"),
  );
  useEffect(() => {
    const observer = new MutationObserver(() => {
      setDark(document.documentElement.classList.contains("dark"));
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class"],
    });
    return () => observer.disconnect();
  }, []);
  return dark;
}

export function EntryEditorForm({
  initialTitle = "",
  initialContent,
  initialVersion,
  initialUpdatedAt,
  conflictVersion = null,
  onResolveConflict,
  onSeal,
  isSaving = false,
  readOnly = false,
  suspendAutoSave = false,
  banner,
  onSave,
  onDirtyChange,
  draftKey,
  uploadFile,
  onAttachmentDrop,
  onExportSvgAttachment,
}: EntryEditorFormProps) {
  const dark = useDarkMode();
  const [title, setTitle] = useState(initialTitle);
  const titleRef = useRef(title);
  titleRef.current = title;

  // No useEffect to sync initialTitle — the component remounts via key on
  // entry switch, and we don't want server refetches (after auto-save) to
  // reset the title input mid-typing.

  const safeInitialContent =
    Array.isArray(initialContent) && initialContent.length > 0
      ? (initialContent as unknown as PartialBlock[])
      : undefined;

  // Capture initial content once per mount — subsequent prop changes from
  // server refetches (e.g. after auto-save) must not recreate the editor.
  const initialContentRef = useRef(safeInitialContent);

  // Stable ref so the upload callback doesn't recreate the editor.
  const uploadFileRef = useRef(uploadFile);
  uploadFileRef.current = uploadFile;

  const onAttachmentDropRef = useRef(onAttachmentDrop);
  onAttachmentDropRef.current = onAttachmentDrop;

  const editor = useCreateBlockNote(
    {
      schema,
      ...(initialContentRef.current ? { initialContent: initialContentRef.current } : {}),
      uploadFile: uploadFileRef.current
        ? async (file: File) => {
            return uploadFileRef.current!(file);
          }
        : undefined,
    },
    // Empty dep array: editor is created once; entry switches remount via key.
    [],
  );

  const [structure, setStructure] = useState<StructureDraft | null>(null);

  useEffect(() => {
    if (readOnly) return;
    const handler = (event: Event) => {
      const { blockId } = (event as CustomEvent<{ blockId: string }>).detail;
      const block = editor.getBlock(blockId);
      if (block?.type === "chemStructure") {
        setStructure({
          blockId,
          drawing: block.props.drawing,
          ket: block.props.ket,
          svgPreview: block.props.svgPreview,
          draftKey: draftKey ? `${draftKey}:structure:${blockId}` : undefined,
        });
      }
    };
    window.addEventListener("edit-chemical-structure", handler);
    return () => window.removeEventListener("edit-chemical-structure", handler);
  }, [editor, readOnly, draftKey]);

  function saveStructure(drawing: string, svg: string) {
    if (!structure) return false;
    const block = editor.getBlock(structure.blockId);
    if (block?.type !== "chemStructure" ||
        block.props.drawing !== structure.drawing || block.props.ket !== structure.ket ||
        block.props.svgPreview !== structure.svgPreview) return false;
    editor.updateBlock(structure.blockId, {
      props: {
        drawing, svgPreview: svg, ket: "", smiles: "",
        url: svg ? `data:image/svg+xml,${encodeURIComponent(svg)}` : "",
      },
    });
    recomputeDirty();
    if (flushDraft()) clearStructureDraft(structure.draftKey);
    setStructure(null);
    return true;
  }

  // --- SVG export from structure context menu -------------------------

  const onExportSvgAttachmentRef = useRef(onExportSvgAttachment);
  onExportSvgAttachmentRef.current = onExportSvgAttachment;

  useEffect(() => {
    const handler = (e: Event) => {
      const { svgPreview, action, filename: eventFilename } = (e as CustomEvent).detail as {
        svgPreview: string;
        action: "download" | "attachment";
        filename?: string;
      };
      if (!svgPreview) return;
      const blob = new Blob([svgPreview], { type: "image/svg+xml" });
      const filename = eventFilename || `structure-${Date.now()}.svg`;

      if (action === "download") {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        a.click();
        URL.revokeObjectURL(url);
      } else if (action === "attachment" && onExportSvgAttachmentRef.current) {
        onExportSvgAttachmentRef.current(blob, filename);
      }
    };
    window.addEventListener("chem-export-svg", handler);
    return () => window.removeEventListener("chem-export-svg", handler);
  }, []);

  // --- save helpers (disabled in readOnly mode) -----------------------

  const savingRef = useRef(false);
  const rerunSaveRef = useRef<null | "auto" | "checkpoint">(null);
  // Version the editor content is based on — NOT the latest version seen via
  // SSE, otherwise a stale tab would claim to be current and overwrite.
  const baseVersionRef = useRef(initialVersion);
  // When the base version was written \u2014 i.e. where a divergence starts.
  const baseUpdatedAtRef = useRef(initialUpdatedAt);
  const [resolving, setResolving] = useState(false);
  const autoSaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const draftTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [draftOffer, setDraftOffer] = useState<Draft | null>(null);

  const onSaveRef = useRef(onSave);
  onSaveRef.current = onSave;

  const onDirtyChangeRef = useRef(onDirtyChange);
  onDirtyChangeRef.current = onDirtyChange;

  const draftKeyRef = useRef(draftKey);
  draftKeyRef.current = draftKey;

  const dirtyRef = useRef(false);
  // Whether the user changed anything in this editor session (seal only then).
  const editedRef = useRef(false);
  const onSealRef = useRef(onSeal);
  onSealRef.current = onSeal;
  const savedSnapshotRef = useRef<{ title: string; content: string }>({
    title: initialTitle,
    content: "",
  });

  const setDirty = useCallback((dirty: boolean) => {
    if (dirtyRef.current === dirty) return;
    dirtyRef.current = dirty;
    onDirtyChangeRef.current?.(dirty);
  }, []);

  const recomputeDirty = useCallback(() => {
    const currentContent = JSON.stringify(
      editor.document as unknown as Array<Record<string, unknown>>,
    );
    const saved = savedSnapshotRef.current;
    setDirty(titleRef.current !== saved.title || currentContent !== saved.content);
  }, [editor, setDirty]);

  // Mirror unsaved changes to localStorage (no-op when clean).
  const flushDraft = useCallback(() => {
    if (draftTimer.current) {
      clearTimeout(draftTimer.current);
      draftTimer.current = null;
    }
    const key = draftKeyRef.current;
    if (!key || readOnly || !dirtyRef.current) return false;
    return writeDraft(key, {
      title: titleRef.current,
      content_blocks: editor.document as unknown as Array<Record<string, unknown>>,
      savedAt: Date.now(),
    });
  }, [editor, readOnly]);

  const scheduleDraft = useCallback(() => {
    if (draftTimer.current) clearTimeout(draftTimer.current);
    draftTimer.current = setTimeout(flushDraft, DRAFT_DELAY);
  }, [flushDraft]);

  useEffect(() => {
    const initialContentJson = JSON.stringify(
      editor.document as unknown as Array<Record<string, unknown>>,
    );
    savedSnapshotRef.current = { title: titleRef.current, content: initialContentJson };
    setDirty(false);

    // Offer to restore a draft left behind by a failed save / closed tab.
    if (draftKey && !readOnly) {
      const draft = readDraft(draftKey);
      if (draft) {
        const differs =
          draft.title !== titleRef.current ||
          JSON.stringify(draft.content_blocks) !== initialContentJson;
        if (differs) setDraftOffer(draft);
        else clearDraft(draftKey);
      }
    }
    // Mount-only: the component remounts (via key) on entry switch / reload.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editor, setDirty]);

  // Declared before `save` so the in-flight re-run can reach the latest save.
  const saveRef = useRef<(checkpoint: boolean) => void>(() => {});

  const save = useCallback(
    (checkpoint: boolean) => {
      if (readOnly) return;
      if (savingRef.current) {
        // Don't drop the request: run again once the in-flight save settles.
        if (checkpoint || !rerunSaveRef.current) {
          rerunSaveRef.current = checkpoint ? "checkpoint" : "auto";
        }
        return;
      }
      if (!checkpoint && (suspendAutoSave || !dirtyRef.current)) return;

      savingRef.current = true;
      const content_blocks = editor.document as unknown as Array<Record<string, unknown>>;
      // Exactly what is sent — edits made while the request is in flight
      // must stay dirty.
      const sent = { title: titleRef.current, content: JSON.stringify(content_blocks) };

      onSaveRef.current({
        title: sent.title,
        content_blocks,
        checkpoint,
        expected_version: baseVersionRef.current,
      })
        .then((result) => {
          if (result) {
            baseVersionRef.current = result.version;
            baseUpdatedAtRef.current = result.updated_at;
          }
          savedSnapshotRef.current = sent;
          setSaveError(null);
          recomputeDirty();
          const key = draftKeyRef.current;
          if (key && !dirtyRef.current) {
            if (draftTimer.current) clearTimeout(draftTimer.current);
            clearDraft(key);
          }
        })
        .catch((err: unknown) => {
          console.error("Entry save failed", err);
          const status = (err as { response?: { status?: number } })?.response?.status;
          // Conflicts get their own (yellow) banner with resolution choices.
          setSaveError(status === 409 ? null : describeSaveError(err));
          flushDraft();
        })
        .finally(() => {
          savingRef.current = false;
          const rerun = rerunSaveRef.current;
          rerunSaveRef.current = null;
          if (rerun === "checkpoint") {
            saveRef.current(true);
          } else if (rerun === "auto") {
            if (autoSaveTimer.current) clearTimeout(autoSaveTimer.current);
            autoSaveTimer.current = setTimeout(() => saveRef.current(false), AUTO_SAVE_DELAY);
          }
        });
    },
    [editor, readOnly, suspendAutoSave, recomputeDirty, flushDraft],
  );
  saveRef.current = save;

  const scheduleAutoSave = useCallback(() => {
    if (readOnly || suspendAutoSave) return;
    if (autoSaveTimer.current) clearTimeout(autoSaveTimer.current);
    autoSaveTimer.current = setTimeout(() => save(false), AUTO_SAVE_DELAY);
  }, [save, readOnly, suspendAutoSave]);

  const flushDraftRef = useRef(flushDraft);
  flushDraftRef.current = flushDraft;

  const resolveConflict = useCallback(
    async (choice: "mine" | "theirs") => {
      if (!onResolveConflict || resolving) return;
      if (autoSaveTimer.current) {
        clearTimeout(autoSaveTimer.current);
        autoSaveTimer.current = null;
      }
      setResolving(true);
      const content_blocks = editor.document as unknown as Array<Record<string, unknown>>;
      try {
        await onResolveConflict({
          choice,
          title: titleRef.current,
          content_blocks,
          base_version: baseVersionRef.current,
          // Last content this editor knew the server had = the shared ancestor.
          base_content_blocks: JSON.parse(savedSnapshotRef.current.content || "[]"),
          base_at: baseUpdatedAtRef.current,
        });
        // Both versions are now on the server (one live, one as a revision).
        savedSnapshotRef.current = { title: titleRef.current, content: JSON.stringify(content_blocks) };
        setDirty(false);
        setSaveError(null);
        if (draftTimer.current) clearTimeout(draftTimer.current);
        if (draftKeyRef.current) clearDraft(draftKeyRef.current);
      } catch (err) {
        console.error("Conflict resolution failed", err);
        setSaveError(describeSaveError(err));
        flushDraft();
      } finally {
        setResolving(false);
      }
    },
    [editor, onResolveConflict, resolving, setDirty, flushDraft],
  );

  // Leaving an edited entry records its state as a revision; unsaved changes
  // ride along in the same request (saved + recorded, or 409 \u2192 kept as draft).
  const seal = useCallback(
    (keepalive: boolean) => {
      if (readOnly || !editedRef.current || !onSealRef.current) return;
      const payload: SealPayload = dirtyRef.current
        ? {
            title: titleRef.current,
            content_blocks: editor.document as unknown as Array<Record<string, unknown>>,
            expected_version: baseVersionRef.current,
          }
        : {};
      void onSealRef.current(payload, { keepalive });
    },
    [editor, readOnly],
  );
  const sealRef = useRef(seal);
  sealRef.current = seal;

  // On unmount (entry switch, revision preview, reload): keep the draft and seal.
  useEffect(() => {
    return () => {
      flushDraftRef.current();
      if (autoSaveTimer.current) {
        clearTimeout(autoSaveTimer.current);
        autoSaveTimer.current = null;
      }
      sealRef.current(false);
    };
  }, []);

  // Warn before closing/reloading the tab with unsaved changes, and make sure
  // the draft hits localStorage even if the browser skips the prompt.
  useEffect(() => {
    if (readOnly) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (!dirtyRef.current) return;
      // Cancel first; some browsers only prompt with a non-empty returnValue.
      e.preventDefault();
      e.returnValue = "You have unsaved changes.";
      flushDraftRef.current();
      return e.returnValue;
    };
    const onPageHide = () => {
      flushDraftRef.current();
      sealRef.current(true);
    };
    const onVisibility = () => {
      if (document.visibilityState === "hidden") flushDraftRef.current();
    };
    // Retry promptly when connectivity returns.
    const onOnline = () => {
      if (dirtyRef.current) saveRef.current(false);
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("online", onOnline);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("online", onOnline);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [readOnly]);

  const restoreDraft = useCallback(async () => {
    if (!draftOffer) return;
    // Record the server's version first, so restoring the draft over it is undoable.
    await onSealRef.current?.({}, { keepalive: false });
    editor.replaceBlocks(editor.document, draftOffer.content_blocks as unknown as PartialBlock[]);
    titleRef.current = draftOffer.title;
    setTitle(draftOffer.title);
    setDraftOffer(null);
    recomputeDirty();
    if (autoSaveTimer.current) clearTimeout(autoSaveTimer.current);
    save(true);
  }, [draftOffer, editor, recomputeDirty, save]);

  const discardDraft = useCallback(() => {
    if (!window.confirm("Discard the unsaved local changes? This cannot be undone.")) return;
    if (draftKey) clearDraft(draftKey);
    setDraftOffer(null);
  }, [draftKey]);

  // --- auto-save on editor content change ----------------------------

  useEffect(() => {
    if (readOnly) return;
    const unsubscribe = editor.onChange(() => {
      editedRef.current = true;
      recomputeDirty();
      scheduleDraft();
      scheduleAutoSave();
    });
    return unsubscribe;
  }, [editor, recomputeDirty, scheduleAutoSave, scheduleDraft, readOnly]);

  // --- auto-save on title change -------------------------------------

  const isFirstTitle = useRef(true);
  useEffect(() => {
    recomputeDirty();
    if (readOnly) return;
    // Skip the initial render / reset from prop sync
    if (isFirstTitle.current) {
      isFirstTitle.current = false;
      return;
    }
    editedRef.current = true;
    scheduleDraft();
    scheduleAutoSave();
  }, [title, recomputeDirty, scheduleAutoSave, scheduleDraft, readOnly]);

  // --- Cmd+S / Ctrl+S = checkpoint save ------------------------------

  useEffect(() => {
    if (readOnly) return;
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "s") {
        e.preventDefault();
        if (autoSaveTimer.current) clearTimeout(autoSaveTimer.current);
        save(true);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [save, readOnly]);

  return (
    <div className="flex h-full flex-col">
      {banner}
      {conflictVersion != null && !readOnly && (
        <div className="flex items-center justify-between gap-3 bg-amber-50 dark:bg-amber-900/30 border-b border-amber-200 dark:border-amber-800 px-4 py-1.5 text-xs text-amber-800 dark:text-amber-200">
          <span>
            This entry was changed elsewhere (v{conflictVersion}) while you were editing. Auto-save
            is paused. Whichever version you don&apos;t keep is saved to Revisions.
          </span>
          <span className="flex shrink-0 gap-3">
            <button
              className="font-medium underline hover:no-underline disabled:opacity-50"
              disabled={resolving}
              onClick={() => resolveConflict("mine")}
            >
              Keep my version
            </button>
            <button
              className="font-medium underline hover:no-underline disabled:opacity-50"
              disabled={resolving}
              onClick={() => resolveConflict("theirs")}
            >
              Use the other version
            </button>
          </span>
        </div>
      )}
      {draftOffer && (
        <div className="flex items-center justify-between gap-3 bg-amber-50 dark:bg-amber-900/30 border-b border-amber-200 dark:border-amber-800 px-4 py-1.5 text-xs text-amber-800 dark:text-amber-200">
          <span>
            Unsaved changes from{" "}
            {new Date(draftOffer.savedAt).toLocaleString()} were found in this browser.
          </span>
          <span className="flex shrink-0 gap-3">
            <button className="font-medium underline hover:no-underline" onClick={restoreDraft}>
              Restore
            </button>
            <button className="underline hover:no-underline" onClick={discardDraft}>
              Discard
            </button>
          </span>
        </div>
      )}
      {saveError && !suspendAutoSave && (
        <div className="flex items-center justify-between gap-3 bg-red-50 dark:bg-red-900/30 border-b border-red-200 dark:border-red-800 px-4 py-1.5 text-xs text-red-800 dark:text-red-200">
          <span>
            Changes not saved ({saveError}). They are kept in this browser and will be
            offered for restore next time you open this entry.
          </span>
          <button
            className="shrink-0 font-medium underline hover:no-underline"
            onClick={() => save(false)}
          >
            Retry
          </button>
        </div>
      )}
      <div className="shrink-0 flex items-center gap-3 border-b border-slate-200 px-4 py-2 dark:border-slate-800">
        <input
          className="w-full rounded border border-slate-300 px-2 py-1 text-lg font-semibold outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 disabled:opacity-60"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Entry title"
          disabled={readOnly}
        />
        {!readOnly && (
          <button
            onClick={() => {
              if (autoSaveTimer.current) clearTimeout(autoSaveTimer.current);
              save(true);
            }}
            disabled={isSaving}
            title="Create revision"
            className="rounded border border-slate-300 p-1.5 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:hover:bg-slate-800"
          >
            <GitCommitHorizontal size={18} />
          </button>
        )}
      </div>
      <div
        className="min-h-0 flex-1 overflow-auto flex flex-col"
        onDragOver={(e) => {
          // Prevent browser default (open file) for all drag types over the editor
          e.preventDefault();
        }}
        onDrop={async (e) => {
          // --- Internal attachment drag from tree ---
          const attachmentId = e.dataTransfer.getData("text/attachment-id");
          if (attachmentId && onAttachmentDropRef.current) {
            e.preventDefault();
            const filename = e.dataTransfer.getData("text/attachment-filename");
            const mimeType = e.dataTransfer.getData("text/attachment-mimetype");
            const url = await onAttachmentDropRef.current({
              attachmentId,
              filename,
              mimeType,
              altKey: e.altKey,
            });
            const block: PartialBlock = mimeType.startsWith("image/")
              ? { type: "image", props: { url, name: filename } }
              : { type: "file", props: { url, name: filename } };
            editor.insertBlocks([block], editor.document[editor.document.length - 1], "after");
            return;
          }

          // --- .md file drop: parse and insert as blocks ---
          const files = Array.from(e.dataTransfer.files);
          const mdFiles = files.filter(
            (f) => f.name.endsWith(".md") || f.name.endsWith(".markdown"),
          );
          if (mdFiles.length > 0) {
            e.preventDefault();
            for (const file of mdFiles) {
              const text = await file.text();
              // Parse markdown on the server
              const { data } = await (await import("../lib/api")).api.post<{
                blocks: Array<Record<string, unknown>>;
                title: string | null;
              }>("/entries/parse-markdown", { markdown: text });
              const blocks = data.blocks as unknown as PartialBlock[];
              if (blocks.length > 0) {
                editor.insertBlocks(
                  blocks,
                  editor.document[editor.document.length - 1],
                  "after",
                );
              }
            }
            return;
          }

          // Other files are handled by BlockNote's built-in uploadFile
        }}
      >
        <BlockNoteView editor={editor} editable={!readOnly} slashMenu={false} formattingToolbar={false} theme={dark ? "dark" : "light"}>
          <FormattingToolbarController formattingToolbar={CustomFormattingToolbar} />
          {!readOnly && (
            <SuggestionMenuController
              triggerCharacter="/"
              getItems={async (query) => {
                const defaults = getDefaultReactSlashMenuItems(editor);
                const chemItem = {
                  title: "Chemical Structure",
                  subtext: "Draw a molecule or reaction",
                  aliases: ["molecule", "structure", "chem", "mol", "molsketch"],
                  group: "Chemistry",
                  icon: <FlaskConical size={18} />,
                  onItemClick: () => {
                    const current = editor.getTextCursorPosition().block;
                    editor.insertBlocks(
                      [{ type: "chemStructure" as never }],
                      current,
                      "after",
                    );
                  },
                };
                const all = [...defaults, chemItem];
                if (!query) return all;
                const q = query.toLowerCase();
                return all.filter(
                  (item) =>
                    item.title.toLowerCase().includes(q) ||
                    item.aliases?.some((a) => a.toLowerCase().includes(q)),
                );
              }}
              floatingUIOptions={{
                useFloatingOptions: {
                  placement: "bottom-start",
                  middleware: [
                    offset(10),
                    flip({ fallbackPlacements: ["top-start"], padding: 10 }),
                    shift({ padding: 10 }),
                    size({
                      apply({ elements, availableHeight }) {
                        elements.floating.style.maxHeight = `${Math.max(0, availableHeight)}px`;
                      },
                      padding: 10,
                    }),
                  ],
                },
              }}
            />
          )}
        </BlockNoteView>
      </div>

      {structure && (
        <Suspense fallback={<p role="status">Loading structure editor…</p>}>
          <StructureEditor
            key={structure.blockId}
            drawing={structure.drawing}
            ket={structure.ket}
            svgPreview={structure.svgPreview}
            draftKey={structure.draftKey}
            onSave={saveStructure}
            onClose={() => setStructure(null)}
          />
        </Suspense>
      )}
    </div>
  );
}
