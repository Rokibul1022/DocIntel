// Checks applied before the server adds the API key to a browser's request.

const ALLOWED_ROOTS = new Set(["documents", "search", "batches", "jobs"]);
const ALLOWED_METHODS = new Set(["GET", "POST", "PATCH"]);
const DEFAULT_HOSTS = "localhost:3000,127.0.0.1:3000";

export interface Rejection {
  status: number;
  code: string;
  message: string;
}

export function hostAllowed(host: string | null, allowed = DEFAULT_HOSTS): boolean {
  const list = allowed.split(",").map((item) => item.trim().toLowerCase());
  return host !== null && list.includes(host.toLowerCase());
}

function originHost(origin: string): string | null {
  try {
    return new URL(origin).host;
  } catch {
    return null;
  }
}

/**
 * Only same-origin requests to known API paths are forwarded. The host check stops DNS
 * rebinding; the origin checks stop other websites from submitting requests.
 */
export function checkRequest(
  method: string,
  path: string[],
  headers: Headers,
  allowedHosts?: string,
): Rejection | null {
  const host = headers.get("host");
  if (!hostAllowed(host, allowedHosts)) {
    return { status: 403, code: "FORBIDDEN_HOST", message: "This host name is not allowed." };
  }
  if (!ALLOWED_METHODS.has(method)) {
    return { status: 405, code: "METHOD_NOT_ALLOWED", message: "Method not allowed." };
  }
  if (!ALLOWED_ROOTS.has(path[0]) || path.some((part) => part === "." || part === "..")) {
    return { status: 404, code: "NOT_FOUND", message: "Not found." };
  }
  if (method !== "GET") {
    const origin = headers.get("origin");
    const site = headers.get("sec-fetch-site");
    const foreignOrigin = origin !== null && originHost(origin) !== host;
    const foreignSite = site !== null && site !== "same-origin" && site !== "none";
    if (foreignOrigin || foreignSite) {
      return { status: 403, code: "CROSS_SITE", message: "Cross-site requests are refused." };
    }
  }
  return null;
}
