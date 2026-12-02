import assert from "node:assert/strict";
import { test } from "node:test";

import { checkRequest, hostAllowed } from "./guard.ts";

const headers = (extra: Record<string, string> = {}) =>
  new Headers({ host: "localhost:3000", ...extra });

test("same-origin requests to API paths pass", () => {
  assert.equal(checkRequest("GET", ["documents"], headers()), null);
  assert.equal(
    checkRequest(
      "POST",
      ["documents"],
      headers({ origin: "http://localhost:3000", "sec-fetch-site": "same-origin" }),
    ),
    null,
  );
});

test("other websites cannot post", () => {
  const foreign = headers({ origin: "https://evil.example" });
  assert.equal(checkRequest("POST", ["documents"], foreign)?.code, "CROSS_SITE");
  const crossSite = headers({ "sec-fetch-site": "cross-site" });
  assert.equal(checkRequest("PATCH", ["documents", "1"], crossSite)?.code, "CROSS_SITE");
  const opaque = headers({ origin: "null" });
  assert.equal(checkRequest("POST", ["jobs"], opaque)?.code, "CROSS_SITE");
});

test("unknown host names are refused (DNS rebinding)", () => {
  const rebound = new Headers({ host: "evil.example:3000" });
  assert.equal(checkRequest("GET", ["documents"], rebound)?.code, "FORBIDDEN_HOST");
  assert.equal(hostAllowed("docs.internal", "docs.internal, localhost:3000"), true);
  assert.equal(hostAllowed(null), false);
});

test("only known paths and methods are forwarded", () => {
  assert.equal(checkRequest("GET", ["health", "x"], headers())?.status, 404);
  assert.equal(checkRequest("GET", ["documents", ".."], headers())?.status, 404);
  assert.equal(checkRequest("DELETE", ["documents"], headers())?.status, 405);
});
