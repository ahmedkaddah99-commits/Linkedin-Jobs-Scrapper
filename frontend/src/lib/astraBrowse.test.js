import test from "node:test";
import assert from "node:assert/strict";
import {buildPersonalizedJobsQuery as query} from "./personalizedJobsApi.js";

test("explicit browse survives pagination and yields to role or company filters", () => {
  const hasBrowse = (filters, cursor) => new URLSearchParams(query(filters, {cursor})).has("browse_all");
  assert.equal(hasBrowse({}), false);
  assert.equal(hasBrowse({browseAll: true}, "next"), true);
  assert.equal(hasBrowse({browseAll: true, role: ["Data Analyst"]}), false);
  assert.equal(hasBrowse({browseAll: true, companyId: "company"}), false);
});
