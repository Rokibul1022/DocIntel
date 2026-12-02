// Calls made from the browser. They go to this server, which adds the API key.

export async function send<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/backend/${path}`, init);
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(errorMessage(body, response.status));
  return body as T;
}

export function errorMessage(body: unknown, status: number): string {
  const error = (body as { error?: { message?: string; detail?: unknown } } | null)?.error;
  if (!error?.message) return `The request failed (HTTP ${status}).`;
  const detail = error.detail;
  if (Array.isArray(detail)) {
    const first = detail[0] as { loc?: unknown[]; msg?: string } | undefined;
    if (first?.msg) return `${first.loc?.slice(1).join(" ")}: ${first.msg}`;
  }
  const filename = (detail as { filename?: string } | null)?.filename;
  return filename ? `${filename}: ${error.message}` : error.message;
}
