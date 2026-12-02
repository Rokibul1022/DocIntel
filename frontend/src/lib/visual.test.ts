import assert from "node:assert/strict";
import { test } from "node:test";

import { confidenceLevel, fileKind, segments, stageIndex, statusTone } from "./visual.ts";

test("status tones", () => {
  assert.equal(statusTone("done"), "good");
  assert.equal(statusTone("needs_review"), "warn");
  assert.equal(statusTone("failed"), "bad");
  assert.equal(statusTone("queued"), "busy");
  assert.equal(statusTone("extracting"), "busy");
});

test("file kinds from a type or a file name", () => {
  assert.equal(fileKind("pdf"), "pdf");
  assert.equal(fileKind("Scan.PDF"), "pdf");
  assert.equal(fileKind("ledger.csv"), "sheet");
  assert.equal(fileKind("xls"), "sheet");
  assert.equal(fileKind("photo.jpeg"), "image");
  assert.equal(fileKind("tiff"), "image");
  assert.equal(fileKind("notes.txt"), "other");
  assert.equal(fileKind("no-extension"), "other");
});

test("stage position", () => {
  assert.equal(stageIndex("queued"), -1);
  assert.equal(stageIndex("ingesting"), 0);
  assert.equal(stageIndex("indexing"), 3);
  assert.equal(stageIndex("done"), 4);
  assert.equal(stageIndex("needs_review"), 4);
});

test("bar segments drop empty groups and add up to 100", () => {
  const result = segments([
    { key: "done", count: 3 },
    { key: "failed", count: 0 },
    { key: "review", count: 1 },
  ]);
  assert.deepEqual(
    result.map((s) => [s.key, s.percent]),
    [
      ["done", 75],
      ["review", 25],
    ],
  );
  assert.deepEqual(segments([{ key: "done", count: 0 }]), []);
});

test("confidence levels use the review threshold", () => {
  assert.equal(confidenceLevel(0.59), "low");
  assert.equal(confidenceLevel(0.6), "medium");
  assert.equal(confidenceLevel(0.85), "high");
});
