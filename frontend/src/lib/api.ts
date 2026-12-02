import "server-only";

import { notFound } from "next/navigation";

export const API_URL = process.env.API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** Fetch from the API on the server, where the key stays. */
export async function api<T>(path: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}/api${path}`, {
      headers: { "X-API-Key": process.env.API_KEY ?? "" },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(503, "The API could not be reached.");
  }
  if (response.status === 404) notFound();
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.error?.message ?? "The request failed.");
  }
  return (await response.json()) as T;
}

/** Like `api`, but returns the error message so the page can show it. */
export async function tryApi<T>(
  path: string,
): Promise<{ data: T; error: null } | { data: null; error: string }> {
  try {
    return { data: await api<T>(path), error: null };
  } catch (error) {
    if (error instanceof ApiError) return { data: null, error: error.message };
    throw error;
  }
}
