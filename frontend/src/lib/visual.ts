// Pure helpers that decide how things look. No React here, so they are easy to test.

export type Tone = "good" | "warn" | "bad" | "busy";

/** Every processing status shares the "busy" tone. */
export function statusTone(status: string): Tone {
  if (status === "done") return "good";
  if (status === "needs_review") return "warn";
  if (status === "failed") return "bad";
  return "busy";
}

export type FileKind = "pdf" | "image" | "sheet" | "other";

export function fileKind(typeOrName: string): FileKind {
  const extension = typeOrName.toLowerCase().split(".").pop() ?? "";
  if (extension === "pdf") return "pdf";
  if (["xlsx", "xls", "csv"].includes(extension)) return "sheet";
  if (["jpg", "jpeg", "png", "tif", "tiff"].includes(extension)) return "image";
  return "other";
}

export const STAGES = [
  { status: "ingesting", label: "Read" },
  { status: "extracting", label: "Extract" },
  { status: "validating", label: "Check" },
  { status: "indexing", label: "Index" },
] as const;

/** How many stages are complete: -1 before the first starts, 4 when finished. */
export function stageIndex(status: string): number {
  if (status === "done" || status === "needs_review") return STAGES.length;
  return STAGES.findIndex((stage) => stage.status === status);
}

export interface Segment {
  key: string;
  count: number;
  percent: number;
}

/** Shares of a bar. Empty groups are left out; the shares add up to 100. */
export function segments(counts: { key: string; count: number }[]): Segment[] {
  const total = counts.reduce((sum, item) => sum + Math.max(item.count, 0), 0);
  if (total === 0) return [];
  return counts
    .filter((item) => item.count > 0)
    .map((item) => ({ ...item, percent: (item.count / total) * 100 }));
}

export type ConfidenceLevel = "high" | "medium" | "low";

/** "Low" matches the validation threshold of 0.6. */
export function confidenceLevel(confidence: number): ConfidenceLevel {
  if (confidence < 0.6) return "low";
  return confidence < 0.85 ? "medium" : "high";
}
