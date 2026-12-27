import type { ExperimentPlan, RunEvidenceResponse } from "../api/run-types";

export interface Revision {
  slot?: "A" | "B";
  study_id: string;
  axes: string[];
  plan: ExperimentPlan;
}

export function documentOf(plan: ExperimentPlan, kind: string) {
  return plan.documents.find(d => d.kind === kind)!;
}

export function differences(a: unknown, b: unknown, path = ""): string[] {
  if (a === b) return [];
  if (a && b && typeof a === "object" && typeof b === "object" && Array.isArray(a) === Array.isArray(b)) {
    const left = a as Record<string, unknown>, right = b as Record<string, unknown>;
    return [...new Set([...Object.keys(left), ...Object.keys(right)])].sort().flatMap(key =>
      differences(left[key], right[key], path ? path + "." + key : key));
  }
  return [path + "   " + (JSON.stringify(a) ?? "absent") + " → " + (JSON.stringify(b) ?? "absent")];
}

export function compareInputs(a: Revision, b: Revision) {
  const model = (r: Revision) => JSON.parse(documentOf(r.plan, "realization").canonical_json);
  const left = model(a), right = model(b);
  const changes = differences(left, right);
  const reasons = [];
  if (documentOf(a.plan, "benchmark").semantic_digest !== documentOf(b.plan, "benchmark").semantic_digest)
    reasons.push("Benchmark definitions differ. No common assessment basis.");
  if (differences(left.quantity_mappings, right.quantity_mappings).length)
    reasons.push("Quantity mappings or transforms differ.");
  if (differences(left.engine, right.engine).length)
    reasons.push("Engine requirements differ. Cross-engine comparison is unsupported.");
  if (differences(a.plan.instances[0]!.units, b.plan.instances[0]!.units).length ||
      differences(a.plan.instances[0]!.quantities, b.plan.instances[0]!.quantities).length)
    reasons.push("Factor quantities or canonical units differ.");
  const study = (r: Revision) => JSON.parse(documentOf(r.plan, "study").canonical_json);
  if (differences(study(a).outcomes, study(b).outcomes).length) reasons.push("Study outcomes differ.");
  return { changes, reasons };
}

export function association(revision: Revision | undefined, run: RunEvidenceResponse) {
  const link = run.experiment;
  const historical = "Historical run · no membership in this experiment claimed";
  if (!revision) return historical;
  const rows = revision.plan.instances;
  if (!rows.some(row=>row.fingerprint===run.provenance?.execution_fingerprint)) return null;
  if (!link || link.plan_digest !== revision.plan.digest) return historical;
  const row = rows[link.ordinal];
  const attempt = row?.attempts[link.attempt - 1];
  if (!row || row.fingerprint!==run.provenance?.execution_fingerprint ||
      row.replicate !== link.replicate || row.seed !== link.seed ||
      row.case_id !== run.case_id || run.study?.semantic_digest !== documentOf(revision.plan,"study").semantic_digest ||
      (attempt && (attempt.run_id !== run.run_id || attempt.state !== "completed"))) return null;
  return (attempt ? "Current batch" : "Historical sealed plan") + " · instance " + link.ordinal + " · " + row.case_id +
    " · replicate " + link.replicate + " · attempt " + link.attempt;
}

export function compatibleTraces(a: RunEvidenceResponse, b: RunEvidenceResponse) {
  const x = a.canonical_trace, y = b.canonical_trace;
  if (a.status !== "verified" || b.status !== "verified" || !x || !y)
    return "Both execution and derived seals must verify and supply a canonical trace.";
  for (const r of [a,b]) {
    const trace=r.canonical_trace!, p=r.provenance;
    if (!p || !r.execution.valid || !r.derived.valid || !r.execution.evidence_digest || !r.derived.evidence_digest ||
        r.execution.run_id !== r.run_id || r.derived.run_id !== r.run_id + "-derived" ||
        p.execution_run_id !== r.run_id || r.execution.evidence_digest !== p.execution_evidence_digest ||
        !p.trajectory_sha256 || p.native["native/samples.parquet"] !== trace.native_samples_sha256 ||
        p.canonical["canonical/series.parquet"] !== trace.series_sha256 ||
        !r.execution.files.some(f=>f.path==="native/samples.parquet" && f.sha256===trace.native_samples_sha256) ||
        !r.derived.files.some(f=>f.path==="canonical/series.parquet" && f.sha256===trace.series_sha256))
      return "Evidence identity mismatch. Reverify both bundles and their series before comparing.";
  }
  if (a.execution.evidence_digest === b.execution.evidence_digest)
    return "Both selections refer to the same sealed execution. Choose two distinct runs.";
  for (const key of ["quantity_id", "quantity_version", "unit", "sign_convention", "frame_id", "sampling_kind", "time_basis", "transform", "source"] as const) {
    if (x[key] !== y[key]) return "Incompatible " + key.replaceAll("_", " ") + ".";
  }
  if (a.provenance?.definitions.benchmark?.semantic_digest !== b.provenance?.definitions.benchmark?.semantic_digest)
    return "Benchmark authorities differ.";
  if (!a.provenance || !b.provenance || !a.provenance.definitions.benchmark || !b.provenance.definitions.benchmark)
    return "Incomplete benchmark provenance.";
  if (x.rows < 2 || x.rows !== y.rows || x.samples[0]?.t !== 0 ||
      x.samples.some((v, i) => v.t !== y.samples[i]?.t || (i > 0 && v.t <= x.samples[i-1]!.t) ||
        !Number.isFinite(y.samples[i]!.value - v.value))) return "No identical, finite sample grid. No interpolation applied.";
  return null;
}

export function manifest(a: Revision, b?: Revision, pair?: [RunEvidenceResponse, RunEvidenceResponse]) {
  const comparison = b ? compareInputs(a, b) : null;
  const evidence = pair?.map((r,i) => ({
    membership: association(i ? b ?? a : a,r), experiment: r.experiment, study: r.study, case_id:r.case_id,
    run_id: r.run_id, status: r.status, reasons: r.reasons, execution: r.execution.evidence_digest,
    derived: r.derived.evidence_digest, provenance: r.provenance, verification: r.verification,
    metrics: r.metrics, checks: r.adapter_checks, trace:r.canonical_trace,
  }));
  return {
    schema: "dynamissimbench.experiment/1", revisions: b ? [a, b] : [a], comparison, evidence,
    method: "StudyPlan · sorted Cartesian levels · canonical units · zero-based replicates · one protected worker",
    residual: "B minus A at identical canonical times only", scope: "Reproduction instructions and operator observations. Reverify sealed bundles independently.",
    samples: pair?.[0].canonical_trace?.samples.map(({t,value},i)=>({
      t, a:value, b:pair[1].canonical_trace!.samples[i]!.value, residual:pair[1].canonical_trace!.samples[i]!.value-value,
    })),
    interpretation: "No empirical validation. No uncertainty, sensitivity or convergence estimate without a qualified design.",
  };
}

export function textReport(data: ReturnType<typeof manifest>) {
  const lines = ["DynamisSimBench · Experiment", data.scope, data.method, data.interpretation];
  data.revisions.forEach(({plan, axes, slot}, i) => {
    lines.push("", (i || slot === "B" ? "Revision B" : "Baseline A") + " · " + plan.digest, ...axes);
    for (const d of plan.documents) lines.push([d.kind, d.identifier, d.version, d.semantic_digest].join(" · "));
    for (const r of plan.instances) {
      lines.push("", [r.case_id, "replicate " + r.replicate, "seed " + r.seed, r.environment, r.fingerprint].join(" · "));
      for (const [key,value] of Object.entries(r.values)) lines.push("  " + key + " = " + value + " " + r.units[key]);
      if (r.exclusion) lines.push("  Excluded · " + r.exclusion);
      else if (!r.attempts.length) lines.push("  Planned only");
      for (const attempt of r.attempts) lines.push("  " + [attempt.run_id ?? "No run", attempt.state, attempt.reason].join(" · "));
    }
  });
  if (data.comparison) lines.push("", "Input differences", ...data.comparison.changes, ...data.comparison.reasons);
  if (data.evidence) {
    lines.push("", data.residual);
    for (const run of data.evidence) {
      lines.push(run.run_id + " · " + run.status, String(run.membership), "Execution " + run.execution, "Derived " + run.derived, ...run.reasons);
      const t=run.trace!;
      lines.push([t.quantity_id,t.quantity_version,t.unit,t.frame_id,t.sign_convention,t.sampling_kind,t.time_basis,t.transform,t.series_sha256].join(" · "));
      for (const c of [...run.verification,...run.checks,...run.metrics]) lines.push(c.label + " · " + c.status + " · " + (c.value ?? "—") + " " + c.unit);
    }
    lines.push("time (s)\tA\tB\tB minus A", ...(data.samples ?? []).map(s=>[s.t,s.a,s.b,s.residual].join("\t")));
  }
  return lines.join("\n");
}

export function download(name: string, text: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], {type: "application/octet-stream"}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
