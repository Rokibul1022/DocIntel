import assert from "node:assert/strict";
import { test } from "node:test";

import {
  chunk,
  fieldLabel,
  highlightParts,
  money,
  positiveInt,
  queryString,
  rejectReason,
  trimDecimal,
} from "./format.ts";

test("upload checks", () => {
  assert.equal(rejectReason("Invoice.PDF", 100), null);
  assert.equal(rejectReason("run.exe", 100), "Unsupported file type");
  assert.equal(rejectReason("noextension", 100), "Unsupported file type");
  assert.equal(rejectReason("big.csv", 51 * 1024 * 1024), "Larger than 50 MB");
});

test("files are grouped per request", () => {
  assert.deepEqual(chunk([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]]);
  assert.deepEqual(chunk([], 2), []);
});

test("snippets are split around matches without using HTML", () => {
  assert.deepEqual(highlightParts("an «office» chair"), [
    { text: "an ", match: false },
    { text: "office", match: true },
    { text: " chair", match: false },
  ]);
  assert.deepEqual(highlightParts("<b>x</b>"), [{ text: "<b>x</b>", match: false }]);
});

test("labels and values", () => {
  assert.equal(fieldLabel("line_items[2].unit_price"), "Line 2 unit price");
  assert.equal(fieldLabel("invoice_number"), "Invoice number");
  assert.equal(money(null, "USD"), "—");
  assert.equal(money("10.00", null), "10.00");
  assert.equal(queryString({ q: "a b", page: 2, from: "" }), "?q=a+b&page=2");
  assert.equal(positiveInt("3", 1), 3);
  assert.equal(positiveInt("-1", 1), 1);
  assert.equal(positiveInt(undefined, 1), 1);
});

test("trailing zeros are trimmed without rounding", () => {
  assert.equal(trimDecimal("18.0000"), "18");
  assert.equal(trimDecimal("389.1200", 2), "389.12");
  assert.equal(trimDecimal("0.1250", 2), "0.125");
  assert.equal(trimDecimal("5", 2), "5.00");
  assert.equal(trimDecimal("-100.0000"), "-100");
  assert.equal(trimDecimal(null), "");
});
