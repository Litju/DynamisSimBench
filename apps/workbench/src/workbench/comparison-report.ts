import type { ResultColumn } from "../api/external-results";
import { COMPARISON_VERSION, type compareExternalResults } from "./external-comparison";
import type { ExternalDiagnostics } from "./external-diagnostics";
import type { ExternalResult } from "./external-samples";

type Comparison = ReturnType<typeof compareExternalResults>;

function declaration({ name, unit, canonical_unit }: ResultColumn) {
  return { name, unit, canonical_unit };
}

// Allowlist persistent facts. Never serialize the application result, session
// handles, full sample arrays or a merger's per-row index.
function source({ metadata }: ExternalResult, diagnostics: ExternalDiagnostics, range: readonly number[]) {
  return {
    file: metadata.source_name,
    sha256: metadata.source_sha256,
    bytes: metadata.size_bytes,
    format: metadata.schema_version,
    rows: metadata.sample_count,
    range_seconds: range,
    columns: metadata.columns.map(declaration),
    diagnostics: diagnostics.version,
    findings: diagnostics.findings.map(f => ({
      check: f.check, label: f.label, quantity: declaration(f.quantity), status: f.status,
      summary: f.summary, method: f.method, limitations: f.limitations,
      affected_count: f.affectedCount, first_affected_row: f.firstAffectedRow,
    })),
  };
}

export function comparisonReport(
  a: ExternalResult, b: ExternalResult,
  diagnosticsA: ExternalDiagnostics, diagnosticsB: ExternalDiagnostics,
  comparison: Comparison,
) {
  const { grid, matched, samples, invalidOrder, pairs, incompatible } = comparison;
  const firstUnpaired = samples.find(s => s.aRow === undefined || s.bRow === undefined);
  return {
    schema: "external-results/compatibility-report-v1",
    method: COMPARISON_VERSION,
    scope: "Loaded CSV snapshots, all rows. Row numbers start at 1 after the header. No interpolation.",
    limits: "Matching names, units and times cannot establish a shared time origin, frame or physical meaning. These checks provide no scientific validation or sealed run evidence.",
    sources: {
      A: source(a, diagnosticsA, comparison.aRange),
      B: source(b, diagnosticsB, comparison.bRange),
    },
    alignment: {
      grid,
      overlap_seconds: comparison.overlap,
      invalid_order: { A: invalidOrder[0], B: invalidOrder[1] },
      // On ambiguous time axes the merge was refused. Zero would imply it ran.
      coverage: grid === "ambiguous" ? null : {
        exact_pairs: matched, a_only: a.rows.length - matched, b_only: b.rows.length - matched,
        first_unpaired: firstUnpaired ? {
          seconds: firstUnpaired.time,
          source: firstUnpaired.aRow === undefined ? "B" : "A",
          row: (firstUnpaired.aRow ?? firstUnpaired.bRow!) + 1,
        } : null,
      },
    },
    matching_declarations: pairs.map(p => declaration(p.quantity)),
    excluded: incompatible.map(item => ({
      reason: !item.a ? "B only" : !item.b ? "A only" : "unit mismatch",
      A: item.a ? declaration(item.a) : null,
      B: item.b ? declaration(item.b) : null,
    })),
  };
}

export function formatComparisonReport(report: ReturnType<typeof comparisonReport>) {
  const { alignment, sources } = report;
  const { coverage, overlap_seconds: overlap } = alignment;
  const describe = (q: ResultColumn) => `${q.name} [${q.unit}] (canonical ${q.canonical_unit})`;
  const lines = [
    "External recordings · A/B compatibility", report.schema, report.scope, report.limits,
    "", "Time alignment", report.method,
    `Grid  ${alignment.grid} (exact binary64 seconds)`,
    overlap ? `Range overlap  ${overlap.join(" to ")} s` : "No range overlap",
  ];
  if (coverage) {
    lines.push(`${coverage.exact_pairs} exact pairs · ${coverage.a_only} A-only · ${coverage.b_only} B-only`);
    const first = coverage.first_unpaired;
    if (first) lines.push(`First unpaired sample  ${first.source} row ${first.row} at ${first.seconds} s`);
  } else {
    const sides = Object.entries(alignment.invalid_order).filter(([, invalid]) => invalid).map(([side]) => side);
    lines.push(`Pairing refused. Time must strictly increase in ${sides.join(" and ")}.`);
  }
  lines.push("", "Matching declarations", ...report.matching_declarations.map(describe));
  if (!report.matching_declarations.length) lines.push("None");
  for (const entry of report.excluded) {
    lines.push(`Excluded (${entry.reason}) · A ${entry.A ? describe(entry.A) : "—"} · B ${entry.B ? describe(entry.B) : "—"}`);
  }
  for (const [side, input] of Object.entries(sources)) {
    lines.push("", `Source ${side} · ${input.file}`, `SHA-256  ${input.sha256}`,
      `${input.format} · ${input.bytes} bytes · ${input.rows} rows · ${input.range_seconds.join(" to ")} s`,
      input.diagnostics);
    for (const f of input.findings) {
      lines.push("", `${f.status} · ${f.label} · ${describe(f.quantity)}`, f.summary);
      if (f.first_affected_row !== undefined) lines.push(`First affected row  ${f.first_affected_row}`);
      lines.push(f.method, f.limitations);
    }
  }
  return lines.join("\n") + "\n";
}
