import { describe, expect, it } from "vitest";

import { comparisonReport, formatComparisonReport } from "./comparison-report";
import { compareExternalResults } from "./external-comparison";
import { diagnoseExternalResult } from "./external-diagnostics";
import type { ExternalResult } from "./external-samples";

const time = { name: "time", unit: "s", canonical_unit: "s" };
const signal = { name: "x", unit: "m", canonical_unit: "m" };

function recording(rows: ExternalResult["rows"], name: string, columns = [time, signal]): ExternalResult {
  return { rows, metadata: {
    result_id: "opaque-handle-do-not-export", source_name: name + ".csv", source_sha256: name.repeat(64),
    size_bytes: 150, sample_count: rows.length, schema_version: "external-results/csv-v1", columns,
  } };
}

function report(a: ExternalResult, b: ExternalResult) {
  const da = diagnoseExternalResult(a);
  const db = diagnoseExternalResult(b);
  return comparisonReport(a, b, da, db, compareExternalResults(
    { result: a, diagnostics: da }, { result: b, diagnostics: db },
  ));
}

describe("recorded comparison report", () => {
  it("retains provenance, exact row references and findings without exporting handles or raw samples", () => {
    const a = recording([[0, 123456.789], [2, null]], "a");
    const b = recording([[0, 3], [1, NaN], [2, 9]], "b");
    const result = report(a, b);
    expect(result.alignment).toMatchObject({ grid: "partial", coverage: {
      exact_pairs: 2, a_only: 0, b_only: 1, first_unpaired: { source: "B", row: 2, seconds: 1 },
    } });
    expect(result.sources.A.findings).toContainEqual(expect.objectContaining({
      check: "missing", status: "FAIL", first_affected_row: 2,
    }));
    expect(result.sources.B.findings).toContainEqual(expect.objectContaining({
      check: "nonfinite", status: "FAIL", first_affected_row: 2,
    }));
    expect(result.matching_declarations).toEqual([signal]);
    for (const output of [JSON.stringify(result), formatComparisonReport(result)]) {
      expect(output).toContain(a.metadata.source_sha256);
      expect(output).toContain(b.metadata.source_sha256);
      expect(output).not.toContain(a.metadata.result_id);
      expect(output).not.toContain("123456.789");
    }
    expect(JSON.stringify(report(a, b))).toBe(JSON.stringify(result));
  });

  it("distinguishes ambiguous time order from zero pairs", () => {
    const b = recording([[3, 2]], "b");
    const ambiguous = report(recording([[0, 1], [0, 2]], "a"), b);
    expect(ambiguous.alignment.coverage).toBeNull();
    expect(formatComparisonReport(ambiguous)).toContain("Pairing refused. Time must strictly increase in A.");
    const disjoint = report(recording([[0, 2]], "a"), b);
    expect(disjoint.alignment.coverage?.exact_pairs).toBe(0);
    expect(disjoint.alignment.overlap_seconds).toBeNull();
    expect(disjoint.alignment.coverage?.first_unpaired).toEqual({ source: "A", row: 1, seconds: 0 });
  });

  it("retains both unit declarations and distinguishes one-sided quantities", () => {
    const a = recording([[0, 2, 1]], "a", [time, signal, { ...signal, name: "y" }]);
    const b = recording([[0, 3, 1]], "b", [time, { ...signal, unit: "cm", canonical_unit: "cm" }, { ...signal, name: "z" }]);
    const result = report(a, b);
    expect(result.excluded.map(x => x.reason)).toEqual(["unit mismatch", "A only", "B only"]);
    expect(result.matching_declarations).toEqual([]);
    expect(result.alignment.coverage?.first_unpaired).toBeNull();
    expect(formatComparisonReport(result)).toContain("A x [m] (canonical m) · B x [cm] (canonical cm)");
  });
});
