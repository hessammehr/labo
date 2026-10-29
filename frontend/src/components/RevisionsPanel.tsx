import { useMemo } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitBranch, RotateCcw } from "lucide-react";

import { api } from "../lib/api";
import { computeDiff, type DiffSummary } from "../lib/diffBlocks";
import type { Entry, UserSearchResult } from "../lib/types";

export type Revision = {
  id: number;
  entry_id: string;
  author_id: string;
  content_blocks: Array<Record<string, unknown>>;
  change_summary: string;
  created_at: string;
  kind?: "manual" | "auto" | "before_restore" | "conflict";
  // kind === "conflict": a version set aside when two editors diverged.
  base_version?: number | null;
  base_content_blocks?: Array<Record<string, unknown>> | null;
  base_at?: string | null;
};

type RevisionRow = Revision & {
  diff: DiffSummary;
  afterContent: Array<Record<string, unknown>>;
  sortAt: string;
  isNewest: boolean;
};

export function RevisionsPanel({
  entry,
  onRestore,
  onPreview,
  activePreviewId,
}: {
  entry: Entry | null;
  onRestore?: () => void;
  onPreview?: (revision: Revision | null) => void;
  activePreviewId?: number | null;
}) {
  const queryClient = useQueryClient();

  const revisionsQuery = useQuery({
    queryKey: ["revisions", entry?.id],
    queryFn: async () => {
      const { data } = await api.get<Revision[]>(`/entries/${entry!.id}/revisions`);
      return data;
    },
    enabled: !!entry,
  });

  const restore = useMutation({
    mutationFn: async ({ entryId, revisionId }: { entryId: string; revisionId: number }) => {
      await api.post(`/entries/${entryId}/revisions/${revisionId}/restore`);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["entries"] });
      await queryClient.invalidateQueries({ queryKey: ["revisions"] });
      onRestore?.();
    },
  });

  const revisions = useMemo(() => revisionsQuery.data ?? [], [revisionsQuery.data]);

  const authorIds = useMemo(() => {
    const ids = new Set<string>();
    for (const r of revisions) if (r.author_id) ids.add(r.author_id);
    return Array.from(ids).sort();
  }, [revisions]);

  const authorsQuery = useQuery({
    queryKey: ["users", authorIds],
    queryFn: async () => {
      const params = new URLSearchParams();
      for (const id of authorIds) params.append("ids", id);
      const { data } = await api.get<UserSearchResult[]>(`/users?${params.toString()}`);
      return data;
    },
    enabled: authorIds.length > 0,
  });

  const authorById = useMemo(() => {
    const map = new Map<string, UserSearchResult>();
    for (const u of authorsQuery.data ?? []) map.set(u.id, u);
    return map;
  }, [authorsQuery.data]);

  // Linear history, newest-first:
  // revision[i].content_blocks = state *before* that update.
  // "after" for revision[i] is revision[i-1].content_blocks, except for
  // i===0 where "after" is the current entry content.
  //
  // Conflict revisions are side branches, not part of that chain: each holds
  // a set-aside version plus the shared ancestor it diverged from. They are
  // diffed against that ancestor, previewed/restored as the set-aside version,
  // and placed in the list at the point of divergence (base_at).
  const rows: RevisionRow[] = useMemo(() => {
    if (!entry || revisions.length === 0) return [];
    const linear = revisions.filter((r) => r.kind !== "conflict");
    const linearRows = linear.map((rev, i) => {
      const before = rev.content_blocks;
      const after =
        i === 0
          ? (entry.content_blocks as Record<string, unknown>[])
          : linear[i - 1].content_blocks;
      return {
        ...rev,
        diff: computeDiff(before, after),
        afterContent: after,
        sortAt: rev.created_at,
        isNewest: i === 0,
      };
    });
    const conflictRows = revisions
      .filter((r) => r.kind === "conflict")
      .map((rev) => ({
        ...rev,
        diff: computeDiff(rev.base_content_blocks ?? [], rev.content_blocks),
        afterContent: rev.content_blocks,
        sortAt: rev.base_at ?? rev.created_at,
        isNewest: false,
      }));
    return [...linearRows, ...conflictRows].sort(
      (a, b) => new Date(b.sortAt).getTime() - new Date(a.sortAt).getTime(),
    );
  }, [entry, revisions]);

  if (!entry) {
    return (
      <div className="flex h-full items-center justify-center text-xs text-slate-500 dark:text-slate-400">
        Select an entry to view history.
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col text-sm">
      <div className="flex-1 overflow-y-auto">
        {revisionsQuery.isLoading && (
          <div className="px-3 py-2 text-xs text-slate-500 dark:text-slate-400">Loading…</div>
        )}

        {!revisionsQuery.isLoading && rows.length === 0 && (
          <div className="px-3 py-2 text-xs text-slate-500 dark:text-slate-400">
            No revisions yet.
          </div>
        )}

        {rows.map((rev) => {
          const isActive = activePreviewId === rev.id;
          const isNewest = rev.isNewest;
          const isConflict = rev.kind === "conflict";
          return (
          <div
            key={rev.id}
            className={`group cursor-pointer border-b border-slate-100 dark:border-slate-800 px-3 py-1.5 ${
              isActive
                ? "bg-blue-50 dark:bg-blue-900/30"
                : "hover:bg-slate-50 dark:hover:bg-slate-800/60"
            }`}
            onClick={() => onPreview?.(isActive || isNewest ? null : { ...rev, content_blocks: rev.afterContent })}
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 min-w-0">
                {isConflict && (
                  <span
                    className="flex shrink-0 items-center gap-0.5 text-[11px] font-medium text-amber-700 dark:text-amber-300"
                    title={`Version set aside during an editing conflict on ${new Date(rev.created_at).toLocaleString()}. It branched from v${rev.base_version ?? "?"}; the diff is relative to that shared ancestor.`}
                  >
                    <GitBranch size={11} />
                    Set aside{rev.base_version != null ? ` · from v${rev.base_version}` : ""}
                  </span>
                )}
                <div className="text-[11px] text-slate-500 dark:text-slate-400">
                  {new Date(rev.sortAt).toLocaleString(undefined, {
                    month: "short",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </div>
                <div
                  className="truncate text-[11px] text-slate-600 dark:text-slate-300"
                  title={authorById.get(rev.author_id)?.email ?? rev.author_id}
                >
                  {authorById.get(rev.author_id)?.name ?? rev.author_id.slice(0, 8)}
                </div>
              </div>
              <button
                title="Restore this revision"
                className="opacity-0 p-0.5 text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100 group-hover:opacity-100"
                onClick={(e) => {
                  e.stopPropagation();
                  restore.mutate({ entryId: entry.id, revisionId: rev.id });
                }}
              >
                <RotateCcw size={12} />
              </button>
            </div>

            <div className="mt-0.5 flex items-center gap-2 text-xs">
              {rev.diff.added > 0 && (
                <span className="font-mono text-green-600 dark:text-green-400">
                  +{rev.diff.added}
                </span>
              )}
              {rev.diff.removed > 0 && (
                <span className="font-mono text-red-600 dark:text-red-400">
                  −{rev.diff.removed}
                </span>
              )}
              {rev.diff.added === 0 && rev.diff.removed === 0 && (
                <span className="text-slate-400 dark:text-slate-500">no block changes</span>
              )}
            </div>

            {rev.diff.headingContext && (
              <div className="mt-0.5 truncate text-[11px] text-slate-600 dark:text-slate-300">
                {rev.diff.headingAction === "added" ? "+ §" : "− §"} {rev.diff.headingContext}
              </div>
            )}
          </div>
          );
        })}
      </div>
    </div>
  );
}
