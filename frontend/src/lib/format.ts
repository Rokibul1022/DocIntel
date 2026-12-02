const FINISHED = new Set(["done", "needs_review", "failed"]);

export const ACCEPTED_EXTENSIONS = [
  ".pdf",
  ".jpg",
  ".jpeg",
  ".png",
  ".tif",
  ".tiff",
  ".xlsx",
  ".xls",
  ".csv",
];
export const MAX_FILE_BYTES = 50 * 1024 * 1024;
export const MAX_FILES_PER_REQUEST = 20;

export function isFinished(status: string): boolean {
  return FINISHED.has(status);
}

export function statusLabel(status: string): string {
  const text = status.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function fieldLabel(name: string): string {
  const line = /^line_items\[(\d+)\]\.(\w+)$/.exec(name);
  if (line) return `Line ${line[1]} ${line[2].replaceAll("_", " ")}`;
  return statusLabel(name);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function formatDateTime(value: string): string {
  return `${value.slice(0, 10)} ${value.slice(11, 16)} UTC`;
}

/** "18.0000" is shown as "18" and "389.1200" as "389.12": zeros only, never rounding. */
export function trimDecimal(value: string | null, minimumPlaces = 0): string {
  if (value === null) return "";
  const match = /^(-?\d+)(?:\.(\d+))?$/.exec(value);
  if (!match) return value;
  const fraction = (match[2] ?? "").replace(/0+$/, "").padEnd(minimumPlaces, "0");
  return fraction ? `${match[1]}.${fraction}` : match[1];
}

export function money(total: string | null, currency: string | null): string {
  if (total === null) return "—";
  return currency ? `${total} ${currency}` : total;
}

/** The reason a file cannot be uploaded, or null. The API repeats these checks. */
export function rejectReason(name: string, size: number): string | null {
  const dot = name.lastIndexOf(".");
  const extension = dot >= 0 ? name.slice(dot).toLowerCase() : "";
  if (!ACCEPTED_EXTENSIONS.includes(extension)) return "Unsupported file type";
  if (size > MAX_FILE_BYTES) return "Larger than 50 MB";
  return null;
}

export function chunk<T>(items: T[], size: number): T[][] {
  const groups: T[][] = [];
  for (let start = 0; start < items.length; start += size) {
    groups.push(items.slice(start, start + size));
  }
  return groups;
}

/** Split a search snippet into plain and highlighted parts (marked with « »). */
export function highlightParts(snippet: string): { text: string; match: boolean }[] {
  return snippet
    .split(/(«[^«»]*»)/)
    .filter(Boolean)
    .map((part) =>
      part.startsWith("«") && part.endsWith("»")
        ? { text: part.slice(1, -1), match: true }
        : { text: part, match: false },
    );
}

/** Build a query string, leaving out empty values. */
export function queryString(values: Record<string, string | number | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

export function positiveInt(value: string | undefined, fallback: number): number {
  const number = Number(value);
  return Number.isInteger(number) && number > 0 ? number : fallback;
}
