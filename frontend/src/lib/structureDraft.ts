type StructureDraft = { source: string; document: string };

export function readStructureDraft(key?: string): StructureDraft | undefined {
  if (!key) return;
  try {
    const draft = JSON.parse(sessionStorage.getItem(key) ?? "null");
    if (typeof draft?.source === "string" && typeof draft.document === "string") return draft;
  } catch {
    // The saved entry is still available if browser storage cannot be read.
  }
}

export function writeStructureDraft(key: string, draft: StructureDraft): boolean {
  try {
    sessionStorage.setItem(key, JSON.stringify(draft));
    return true;
  } catch {
    return false;
  }
}

export function clearStructureDraft(key?: string) {
  if (!key) return;
  try {
    sessionStorage.removeItem(key);
  } catch {
    // Browser storage can be disabled.
  }
}
