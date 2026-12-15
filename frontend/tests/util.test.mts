import assert from "node:assert/strict";
import test from "node:test";
import { chartPath, label, timelineSearch } from "../src/api.ts";

test("patient identifiers use one URL segment", () => {
  assert.equal(chartPath("sample/x", "/timeline"), "/patients/sample%2Fx/timeline");
});
test("timeline filters omit unset fields", () => {
  assert.equal(timelineSearch("", "", ""), "");
  assert.equal(timelineSearch("laboratory", "2025-01-01", ""), "?kind=laboratory&after=2025-01-01");
});
test("structured statuses have readable labels", () => {
  assert.equal(label("pending_review"), "Pending review");
});
