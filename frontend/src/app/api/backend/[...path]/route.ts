import type { NextRequest } from "next/server";

import { API_URL } from "@/lib/api";
import { checkRequest } from "@/lib/guard";

const REQUEST_HEADERS = ["content-type", "content-length"];
const RESPONSE_HEADERS = ["content-type", "content-length", "content-disposition", "cache-control"];

function problem(status: number, code: string, message: string) {
  return Response.json({ error: { code, message, detail: null } }, { status });
}

/** Forward an allowed request to the API, adding the key that only the server knows. */
async function forward(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  const rejected = checkRequest(request.method, path, request.headers, process.env.ALLOWED_HOSTS);
  if (rejected) return problem(rejected.status, rejected.code, rejected.message);

  const headers = new Headers({ "X-API-Key": process.env.API_KEY ?? "" });
  for (const name of REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const target = `${API_URL}/api/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`;
  let upstream: Response;
  try {
    // `duplex` is required to stream an upload instead of holding it in memory.
    const init: RequestInit & { duplex?: "half" } = {
      method: request.method,
      headers,
      cache: "no-store",
      redirect: "manual",
      body: request.method === "GET" ? undefined : request.body,
      duplex: "half",
    };
    upstream = await fetch(target, init);
  } catch {
    return problem(502, "API_UNREACHABLE", "The API could not be reached.");
  }
  const passed = new Headers();
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) passed.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers: passed });
}

export { forward as GET, forward as PATCH, forward as POST };
