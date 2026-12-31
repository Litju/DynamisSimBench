/**
 * Runtime decoders for the study-catalogue and run read models.
 *
 * The discipline of `decode.ts` and `laboratory-decode.ts`: total functions over `unknown` that
 * return a fresh value assembled from validated fields, or `null` when the body is not the
 * published read model. Digests must be 64 lowercase hex, numbers must be finite, closed
 * vocabularies are closed. A run identifier must be the shape the run service mints, so an
 * identifier can never smuggle a path segment into a later request.
 *
 * The evidence read model is *projected*: the sealed run record, provenance and assessment are
 * large documents whose authority is the bundle; the workbench keeps the links it draws and
 * checks the ones it relies on (every digest it shows is a digest).
 */

import {
  type AdapterCheckView,
  FACTOR_DISPLAYS,
  RUN_PROGRESS_STATES,
  RUN_READ_STATUSES,
  type AdapterIdentity,
  type BundleFile,
  type BundleVerification,
  type CanonicalTraceSample,
  type CanonicalTraceView,
  type CatalogueFactor,
  type CatalogueStudy,
  type DefinitionIdentity,
  type ExperimentPlan,
  type MetricView,
  type OpenSimBodyView,
  type OpenSimChannel,
  type OpenSimCoordinateView,
  type OpenSimIkView,
  type OpenSimInverseDynamicsBodyView,
  type OpenSimInverseDynamicsCalibrationView,
  type OpenSimInverseDynamicsCoordinateView,
  type OpenSimInverseDynamicsDifferentiationView,
  type OpenSimInverseDynamicsExternalLoadsView,
  type OpenSimInverseDynamicsKinematicsView,
  type OpenSimInverseDynamicsMarkerView,
  type OpenSimInverseDynamicsModelView,
  type OpenSimInverseDynamicsRunResponse,
  type OpenSimInverseDynamicsSolverView,
  type OpenSimInverseDynamicsSummaryView,
  type OpenSimMeasurementView,
  type OpenSimMethodView,
  type OpenSimMusculoskeletalClaimsView,
  type OpenSimMusculoskeletalMethodsView,
  type OpenSimMusculoskeletalModelView,
  type OpenSimMusculoskeletalMuscleView,
  type OpenSimMusculoskeletalPathPointView,
  type OpenSimMusculoskeletalRecruitmentView,
  type OpenSimMusculoskeletalReserveView,
  type OpenSimMusculoskeletalRunResponse,
  type OpenSimMusculoskeletalSummaryView,
  type OpenSimMarkerView,
  type OpenSimModelView,
  type OpenSimRunResponse,
  type OpenSimScalingView,
  type OpenSimSeries,
  type OutcomeCounts,
  type PreflightResponse,
  type ProvenanceView,
  type RunEntry,
  type RunEvidenceResponse,
  type RunListResponse,
  type RunProgressResponse,
  type RunRefusal,
  type RunStatus,
  type StudyCatalogueResponse,
  type VerificationCheckView,
} from "./run-types";

type JsonObject = Record<string, unknown>;

const SHA256 = /^[0-9a-f]{64}$/;
const IDENTIFIER = /^[A-Za-z0-9_.:@-]{1,128}$/;
/** `run-<10 hex of the execution fingerprint>-<3 digits>`, as the run service mints it. */
export const RUN_ID = /^run-[0-9a-f]{10}-\d{3}$/;
const MAX_TEXT = 2_000;

function asObject(value: unknown): JsonObject | null {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as JsonObject) : null;
}

function list<T>(value: unknown, decode: (item: unknown) => T | null): T[] | null {
  if (!Array.isArray(value)) {
    return null;
  }
  const decoded: T[] = [];
  for (const item of value) {
    const element = decode(item);
    if (element === null) {
      return null;
    }
    decoded.push(element);
  }
  return decoded;
}

function finite(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function count(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.length <= MAX_TEXT ? value : null;
}

function identifier(value: unknown): string | null {
  return typeof value === "string" && IDENTIFIER.test(value) ? value : null;
}

function digest(value: unknown): string | null {
  return typeof value === "string" && SHA256.test(value) ? value : null;
}

function runId(value: unknown): string | null {
  return typeof value === "string" && RUN_ID.test(value) ? value : null;
}

function bool(value: unknown): boolean | null {
  return typeof value === "boolean" ? value : null;
}

/** `null` stays `null`; anything else must decode. `undefined` marks a failure. */
function nullable<T>(value: unknown, decode: (item: unknown) => T | null): T | null | undefined {
  if (value === null) {
    return null;
  }
  const decoded = decode(value);
  return decoded === null ? undefined : decoded;
}

function oneOf<T extends string>(vocabulary: readonly T[], value: unknown): T | null {
  return vocabulary.some((member) => member === value) ? (value as T) : null;
}

function record<T>(value: unknown, decodeKey: (key: string) => string | null, decodeValue: (item: unknown) => T | null): Record<string, T> | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const decoded: Record<string, T> = {};
  for (const [key, item] of Object.entries(object)) {
    const element = decodeValue(item);
    if (decodeKey(key) === null || element === null) {
      return null;
    }
    decoded[key] = element;
  }
  return decoded;
}

const numbers = (value: unknown) => record(value, identifier, finite);
const relativePath = (value: unknown): string | null =>
  typeof value === "string" && /^[A-Za-z0-9_.-]+(?:\/[A-Za-z0-9_.-]+)*$/.test(value) && !value.split("/").includes("..") && value.length <= 256
    ? value
    : null;

// --- catalogue --------------------------------------------------------------------------------

function decodeFactor(value: unknown): CatalogueFactor | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const factorId = identifier(object.factor_id);
  const label = text(object.label);
  const quantityId = identifier(object.quantity_id);
  const unit = text(object.unit);
  const lower = finite(object.lower);
  const upper = finite(object.upper);
  const nominal = finite(object.nominal);
  const display = oneOf(FACTOR_DISPLAYS, object.display);
  const choices = list(object.choices, finite);
  if (
    factorId === null ||
    label === null ||
    quantityId === null ||
    unit === null ||
    lower === null ||
    upper === null ||
    nominal === null ||
    display === null ||
    choices === null ||
    !(lower <= nominal && nominal <= upper) ||
    choices.some((choice) => choice < lower || choice > upper)
  ) {
    return null;
  }
  return { factor_id: factorId, label, quantity_id: quantityId, unit, lower, upper, nominal, display, choices };
}

function decodeStudy(value: unknown): CatalogueStudy | null {
  const object = asObject(value);
  const realization = asObject(object?.realization);
  if (object === null || realization === null) {
    return null;
  }
  const studyId = identifier(object.study_id);
  const version = text(object.version);
  const label = text(object.label);
  const question = text(object.research_question);
  const realizationId = identifier(realization.identifier);
  const realizationVersion = text(realization.version);
  const realizationLabel = text(realization.label);
  const platform = text(object.platform);
  const environment = text(object.environment);
  const executable = bool(object.executable);
  const reason = text(object.reason);
  const factors = list(object.factors, decodeFactor);
  const presets = record(object.presets, identifier, numbers);
  const limitations = list(object.limitations, text);
  if (
    studyId === null ||
    version === null ||
    label === null ||
    question === null ||
    realizationId === null ||
    realizationVersion === null ||
    realizationLabel === null ||
    platform === null ||
    environment === null ||
    executable === null ||
    reason === null ||
    factors === null ||
    presets === null ||
    limitations === null
  ) {
    return null;
  }
  const known = new Set(factors.map((factor) => factor.factor_id));
  if (known.size !== factors.length || !Object.values(presets).every((preset) => Object.keys(preset).every((key) => known.has(key)))) {
    return null;
  }
  return {
    study_id: studyId,
    version,
    label,
    research_question: question,
    realization: { identifier: realizationId, version: realizationVersion, label: realizationLabel },
    platform,
    environment,
    executable,
    reason,
    factors,
    presets,
    limitations,
  };
}

/** `GET /workspaces/{id}/studies` */
export function decodeStudyCatalogueResponse(value: unknown): StudyCatalogueResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const studies = list(object.studies, decodeStudy);
  const invalid = count(object.invalid_documents);
  if (studies === null || invalid === null) {
    return null;
  }
  return { studies, invalid_documents: invalid };
}

// --- preflight and progress -------------------------------------------------------------------

function decodeRefusal(value: unknown): RunRefusal | null {
  const object = asObject(value);
  const code = identifier(object?.code);
  const message = text(object?.message);
  return code === null || message === null ? null : { code, message };
}

function decodeDefinition(value: unknown): DefinitionIdentity | null {
  const object = asObject(value);
  const id = identifier(object?.identifier);
  const version = text(object?.version);
  const semantic = digest(object?.semantic_digest);
  return id === null || version === null || semantic === null ? null : { identifier: id, version, semantic_digest: semantic };
}

function decodeAdapter(value: unknown): AdapterIdentity | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const adapterId = identifier(object.adapter_id);
  const adapterVersion = text(object.adapter_version);
  const implementation = nullable(object.implementation_digest, digest);
  const engine = nullable(object.engine, text);
  const engineVersion = nullable(object.engine_version, text);
  const python = nullable(object.python_version, text);
  const platform = nullable(object.platform, text);
  const closure = nullable(object.dependency_closure_digest, digest);
  if (
    adapterId === null ||
    adapterVersion === null ||
    implementation === undefined ||
    engine === undefined ||
    engineVersion === undefined ||
    python === undefined ||
    platform === undefined ||
    closure === undefined
  ) {
    return null;
  }
  return {
    adapter_id: adapterId,
    adapter_version: adapterVersion,
    implementation_digest: implementation,
    engine,
    engine_version: engineVersion,
    python_version: python,
    platform,
    dependency_closure_digest: closure,
  };
}

/** `POST /workspaces/{id}/runs/preflight` */
export function decodePreflightResponse(value: unknown): PreflightResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const decision = oneOf(["ready", "refused"] as const, object.decision);
  const refusals = list(object.refusals, decodeRefusal);
  const request = nullable(object.request_digest, digest);
  const fingerprint = digest(object.execution_fingerprint);
  const study = decodeDefinition(object.study);
  const definitions = record(object.definitions, identifier, decodeDefinition);
  const configuration = numbers(object.configuration);
  const adapter = decodeAdapter(object.adapter);
  const timeout = finite(object.timeout_seconds);
  if (
    decision === null ||
    refusals === null ||
    request === undefined ||
    fingerprint === null ||
    study === null ||
    definitions === null ||
    configuration === null ||
    adapter === null ||
    timeout === null ||
    // A ready decision has no refusals; a refused one names at least one.
    (decision === "ready") !== (refusals.length === 0)
  ) {
    return null;
  }
  return {
    decision,
    refusals,
    request_digest: request,
    execution_fingerprint: fingerprint,
    study,
    definitions,
    configuration,
    adapter,
    timeout_seconds: timeout,
  };
}

/** `POST /runs`, `GET /runs/{run}/progress`, `POST /runs/{run}/cancel` */
export function decodeRunProgressResponse(value: unknown): RunProgressResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const id = runId(object.run_id);
  const studyId = identifier(object.study_id);
  const caseId = identifier(object.case_id);
  const configuration = numbers(object.configuration);
  const state = oneOf(RUN_PROGRESS_STATES, object.state);
  const active = bool(object.active);
  const lifecycle = list(object.lifecycle, identifier);
  const refusals = list(object.refusals, decodeRefusal);
  const message = text(object.message);
  const execution = nullable(object.execution_evidence_digest, digest);
  const derived = nullable(object.derived_evidence_digest, digest);
  const outcome = nullable(object.derived_outcome, identifier);
  const elapsed = finite(object.elapsed_s);
  if (
    id === null ||
    studyId === null ||
    caseId === null ||
    configuration === null ||
    state === null ||
    active === null ||
    lifecycle === null ||
    refusals === null ||
    message === null ||
    execution === undefined ||
    derived === undefined ||
    outcome === undefined ||
    elapsed === null
  ) {
    return null;
  }
  return {
    run_id: id,
    study_id: studyId,
    case_id: caseId,
    configuration,
    state,
    active,
    lifecycle,
    refusals,
    message,
    execution_evidence_digest: execution,
    derived_evidence_digest: derived,
    derived_outcome: outcome,
    elapsed_s: elapsed,
  };
}

// --- run list -----------------------------------------------------------------------------------

function decodeCounts(value: unknown): OutcomeCounts | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const pass = count(object.pass);
  const fail = count(object.fail);
  const notEvaluated = count(object.not_evaluated);
  const reported = count(object.reported ?? 0);
  if (pass === null || fail === null || notEvaluated === null || reported === null) {
    return null;
  }
  return { pass, fail, not_evaluated: notEvaluated, reported };
}

function decodeRunEntry(value: unknown): RunEntry | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const id = runId(object.run_id);
  const status = oneOf<RunStatus>([...RUN_READ_STATUSES, ...RUN_PROGRESS_STATES], object.status);
  const reasons = list(object.reasons, text);
  // A sealed failure may predate derivation and have no case metadata. Use the
  // existing empty label only for explicit absence on a non-playable entry.
  const caseId = object.case_id === null && status !== "verified" ? ""
    : object.case_id === "" ? "" : identifier(object.case_id);
  const configuration = numbers(object.configuration);
  const realizationId =
    object.realization_id === undefined || object.realization_id === null
      ? null
      : identifier(object.realization_id);
  if (object.realization_id !== undefined && object.realization_id !== null && realizationId === null) {
    return null;
  }
  const progress = nullable(object.progress, decodeRunProgressResponse);
  const execution = nullable(object.execution_evidence_digest, digest);
  const derived = nullable(object.derived_evidence_digest, digest);
  const trajectory = nullable(object.trajectory_sha256, digest);
  const completed = nullable(object.completed, bool);
  const timestep = nullable(object.timestep_s, finite);
  const duration = nullable(object.duration_s, finite);
  const frames = nullable(object.frame_count, count);
  const checks = decodeCounts(object.checks);
  const metrics = decodeCounts(object.metrics);
  const verification = decodeCounts(object.verification);
  if (
    id === null ||
    status === null ||
    reasons === null ||
    caseId === null ||
    configuration === null ||
    progress === undefined ||
    execution === undefined ||
    derived === undefined ||
    trajectory === undefined ||
    completed === undefined ||
    timestep === undefined ||
    duration === undefined ||
    frames === undefined ||
    checks === null ||
    metrics === null ||
    verification === null ||
    (progress !== null && progress.run_id !== id)
  ) {
    return null;
  }
  return {
    run_id: id,
    status,
    reasons,
    case_id: caseId,
    configuration,
    ...(realizationId !== null ? { realization_id: realizationId } : {}),
    progress,
    execution_evidence_digest: execution,
    derived_evidence_digest: derived,
    trajectory_sha256: trajectory,
    completed,
    timestep_s: timestep,
    duration_s: duration,
    frame_count: frames,
    checks,
    metrics,
    verification,
  };
}

/** `GET /workspaces/{id}/runs` */
export function decodeRunListResponse(value: unknown): RunListResponse | null {
  const object = asObject(value);
  const runs = list(object?.runs, decodeRunEntry);
  if (runs === null || new Set(runs.map((run) => run.run_id)).size !== runs.length) {
    return null;
  }
  return { runs };
}

// --- evidence -------------------------------------------------------------------------------------

function decodeBundleFile(value: unknown): BundleFile | null {
  const object = asObject(value);
  const path = relativePath(object?.path);
  const sha = digest(object?.sha256);
  const size = count(object?.size_bytes);
  return path === null || sha === null || size === null ? null : { path, sha256: sha, size_bytes: size };
}

function decodeBundle(value: unknown): BundleVerification | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const valid = bool(object.valid);
  const defects = list(object.defects, text);
  const id = nullable(object.run_id ?? null, text);
  const outcome = nullable(object.outcome ?? null, identifier);
  const evidence = nullable(object.evidence_digest ?? null, digest);
  const files = list(object.files, decodeBundleFile);
  if (valid === null || defects === null || id === undefined || outcome === undefined || evidence === undefined || files === null) {
    return null;
  }
  return { valid, defects, run_id: id, outcome, evidence_digest: evidence, files };
}

function decodeVerificationCheck(value: unknown): VerificationCheckView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const checkId = identifier(object.check_id);
  const category = text(object.category);
  const label = text(object.label);
  const method = text(object.method);
  const unit = text(object.unit);
  const checkValue = nullable(object.value ?? null, finite);
  const tolerance = nullable(object.tolerance ?? null, finite);
  const status = identifier(object.status);
  const detail = text(object.detail ?? "");
  if (
    checkId === null ||
    category === null ||
    label === null ||
    method === null ||
    unit === null ||
    checkValue === undefined ||
    tolerance === undefined ||
    status === null ||
    detail === null
  ) {
    return null;
  }
  return { check_id: checkId, category, label, method, unit, value: checkValue, tolerance, status, detail };
}

function decodeMetric(value: unknown): MetricView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const metricId = identifier(object.metric_id);
  const quantityId = identifier(object.quantity_id);
  const label = text(object.label);
  const description = text(object.description);
  const aggregation = text(object.aggregation);
  const unit = text(object.unit);
  const metricValue = nullable(object.value ?? null, finite);
  const operator = nullable(object.operator ?? null, identifier);
  const threshold = nullable(object.threshold ?? null, finite);
  const status = identifier(object.status);
  if (
    metricId === null ||
    quantityId === null ||
    label === null ||
    description === null ||
    aggregation === null ||
    unit === null ||
    metricValue === undefined ||
    operator === undefined ||
    threshold === undefined ||
    status === null
  ) {
    return null;
  }
  return {
    metric_id: metricId,
    quantity_id: quantityId,
    label,
    description,
    aggregation,
    unit,
    value: metricValue,
    operator,
    threshold,
    status,
  };
}

function decodeProvenance(value: unknown): ProvenanceView | null | undefined {
  const object = asObject(value);
  if (object === null) {
    return undefined;
  }
  if (Object.keys(object).length === 0) {
    return null; // nothing could be read from a rejected derived bundle
  }
  const execution = asObject(object.execution);
  const adapter = asObject(object.adapter);
  if (execution === null || adapter === null) {
    return undefined;
  }
  const executionRun = runId(execution.run_id);
  const executionDigest = digest(execution.evidence_digest);
  const executionOutcome = identifier(execution.outcome);
  const native = record(execution.native, relativePath, digest);
  const sources = record(object.source_documents, identifier, relativePath);
  const definitionsObject = asObject(object.definitions);
  const fingerprint = digest(object.execution_fingerprint);
  const inputs = digest(object.input_manifest_digest);
  const request = nullable(object.preflight_request_digest ?? null, digest);
  const adapterId = identifier(adapter.adapter_id);
  const adapterVersion = text(adapter.adapter_version);
  const engine = text(adapter.engine);
  const engineVersion = text(adapter.engine_version);
  const implementation = nullable(adapter.implementation_digest ?? null, digest);
  const trajectory = nullable(object.trajectory_sha256 ?? null, digest);
  const canonical = record(object.canonical, relativePath, digest);
  const derivation = record(object.derivation_implementation, (key) => (key.length <= 128 ? key : null), digest);
  const claim = text(object.claim);
  if (
    executionRun === null ||
    executionDigest === null ||
    executionOutcome === null ||
    native === null ||
    sources === null ||
    definitionsObject === null ||
    fingerprint === null ||
    inputs === null ||
    request === undefined ||
    adapterId === null ||
    adapterVersion === null ||
    engine === null ||
    engineVersion === null ||
    implementation === undefined ||
    trajectory === undefined ||
    canonical === null ||
    derivation === null ||
    claim === null
  ) {
    return undefined;
  }
  const definitions: Record<string, DefinitionIdentity> = {};
  for (const [key, entry] of Object.entries(definitionsObject)) {
    const reference = asObject(entry);
    const semantic = asObject(reference?.semantic_digest);
    const decoded = decodeDefinition({
      identifier: reference?.identifier,
      version: reference?.version,
      semantic_digest: semantic?.hex,
    });
    if (identifier(key) === null || decoded === null) {
      return undefined;
    }
    definitions[key] = decoded;
  }
  return {
    execution_run_id: executionRun,
    execution_evidence_digest: executionDigest,
    execution_outcome: executionOutcome,
    native,
    source_documents: sources,
    definitions,
    execution_fingerprint: fingerprint,
    input_manifest_digest: inputs,
    preflight_request_digest: request,
    adapter: {
      adapter_id: adapterId,
      adapter_version: adapterVersion,
      engine,
      engine_version: engineVersion,
      implementation_digest: implementation,
    },
    trajectory_sha256: trajectory,
    canonical,
    derivation_implementation: derivation,
    claim,
  };
}

function decodeCanonicalTraceSample(value: unknown): CanonicalTraceSample | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const t = finite(object.t);
  const sampleValue = finite(object.value);
  return t === null || sampleValue === null ? null : { t, value: sampleValue };
}

function decodeCanonicalTrace(value: unknown): CanonicalTraceView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const quantityId = identifier(object.quantity_id);
  const quantityVersion = text(object.quantity_version);
  const label = text(object.label);
  const description = text(object.description);
  const unit = text(object.unit);
  const frameId = identifier(object.frame_id);
  const signConvention = text(object.sign_convention);
  const samplingKind = identifier(object.sampling_kind);
  const timeBasis = identifier(object.time_basis);
  const transform = text(object.transform);
  const source = identifier(object.source);
  const rows = count(object.rows);
  const seriesSha256 = digest(object.series_sha256);
  const catalogueSchema = text(object.catalogue_schema);
  const nativeSamplesSha256 = digest(object.native_samples_sha256);
  const claim = text(object.claim);
  const limitations = list(object.limitations, text);
  const samples = list(object.samples, decodeCanonicalTraceSample);
  if (
    quantityId === null ||
    quantityVersion === null ||
    label === null ||
    description === null ||
    unit === null ||
    frameId === null ||
    signConvention === null ||
    samplingKind === null ||
    timeBasis === null ||
    transform === null ||
    source === null ||
    rows === null ||
    seriesSha256 === null ||
    catalogueSchema === null ||
    nativeSamplesSha256 === null ||
    claim === null ||
    limitations === null ||
    samples === null ||
    samples.length !== rows
  ) {
    return null;
  }
  return {
    quantity_id: quantityId,
    quantity_version: quantityVersion,
    label,
    description,
    unit,
    frame_id: frameId,
    sign_convention: signConvention,
    sampling_kind: samplingKind,
    time_basis: timeBasis,
    transform,
    source,
    rows,
    series_sha256: seriesSha256,
    catalogue_schema: catalogueSchema,
    native_samples_sha256: nativeSamplesSha256,
    claim,
    limitations,
    samples,
  };
}

function decodeAdapterCheck(value: unknown): AdapterCheckView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const criterionId = identifier(object.criterion_id);
  const group = text(object.group);
  const label = text(object.label);
  const unit = text(object.unit);
  const bound = text(object.bound);
  const rationale = text(object.rationale);
  const checkValue = nullable(object.value ?? null, finite);
  const status = identifier(object.status);
  if (
    criterionId === null ||
    group === null ||
    label === null ||
    unit === null ||
    bound === null ||
    rationale === null ||
    checkValue === undefined ||
    status === null
  ) {
    return null;
  }
  return { criterion_id: criterionId, group, label, unit, bound, rationale, value: checkValue, status };
}

/** `GET /workspaces/{id}/runs/{run}/evidence` */
export function decodeRunEvidenceResponse(value: unknown): RunEvidenceResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const id = runId(object.run_id);
  const status = oneOf(RUN_READ_STATUSES, object.status);
  const reasons = list(object.reasons, text);
  const execution = decodeBundle(object.execution);
  const derived = decodeBundle(object.derived);
  const runRecord = asObject(object.run_record);
  const provenance = decodeProvenance(object.provenance);
  const verification = list(object.verification, decodeVerificationCheck);
  const assessment = asObject(object.assessment);
  if (
    id === null ||
    status === null ||
    reasons === null ||
    execution === null ||
    derived === null ||
    runRecord === null ||
    provenance === undefined ||
    verification === null ||
    assessment === null
  ) {
    return null;
  }
  const factorCase = asObject(runRecord.factor_case);
  let experiment: RunEvidenceResponse["experiment"];
  const study = decodeDefinition(runRecord.study);
  if (runRecord.experiment !== undefined) {
    const link = asObject(runRecord.experiment);
    const plan_digest = digest(link?.plan_digest);
    const ordinal = count(link?.ordinal), replicate = count(link?.replicate), attempt = count(link?.attempt);
    const seed = identifier(link?.seed);
    if (!study || !plan_digest || ordinal === null || ordinal >= 128 || replicate === null ||
        !attempt || attempt > 8 || !seed || !/^-?\d+$/.test(seed)) return null;
    experiment = {plan_digest, ordinal, replicate, attempt, seed};
  }
  const caseId = factorCase === null ? null : identifier(factorCase.case_id);
  const configuration = factorCase === null ? {} : numbers(factorCase.values);
  const failure = runRecord.failure === undefined || runRecord.failure === null ? null : text(runRecord.failure);
  const metrics = assessment.metrics === undefined ? [] : list(assessment.metrics, decodeMetric);
  const adapterChecks = assessment.adapter_checks === undefined ? [] : list(assessment.adapter_checks, decodeAdapterCheck);
  const claim = assessment.claim ?? runRecord.claim ?? null;
  let canonicalTrace: CanonicalTraceView | null = null;
  if (object.canonical_trace !== undefined && object.canonical_trace !== null) {
    canonicalTrace = decodeCanonicalTrace(object.canonical_trace);
  }
  if (
    configuration === null ||
    metrics === null ||
    adapterChecks === null ||
    (claim !== null && text(claim) === null) ||
    (canonicalTrace === null && object.canonical_trace !== undefined && object.canonical_trace !== null) ||
    (status !== "verified" && canonicalTrace !== null)
  ) {
    return null;
  }
  // A verified run has both seals, its provenance and its verification; anything less is not.
  if (status === "verified" && (!execution.valid || !derived.valid || provenance === null || verification.length === 0)) {
    return null;
  }
  return {
    run_id: id,
    status,
    reasons,
    execution,
    derived,
    case_id: caseId,
    configuration,
    failure,
    provenance,
    verification,
    metrics,
    adapter_checks: adapterChecks,
    claim: claim === null ? null : (claim as string),
    canonical_trace: canonicalTrace,
    ...(study ? { study } : {}),
    ...(experiment ? { experiment } : {}),
  };
}

// --- OpenSim scaling/IK read model ---------------------------------------------------------------

function finiteArray(value: unknown, expected?: number): number[] | null {
  if (!Array.isArray(value) || (expected !== undefined && value.length !== expected)) {
    return null;
  }
  const decoded: number[] = [];
  for (const item of value) {
    const number = finite(item);
    if (number === null) {
      return null;
    }
    decoded.push(number);
  }
  return decoded;
}

function textArray(value: unknown): string[] | null {
  if (!Array.isArray(value)) {
    return null;
  }
  const decoded: string[] = [];
  for (const item of value) {
    const entry = text(item);
    if (entry === null) {
      return null;
    }
    decoded.push(entry);
  }
  return decoded;
}

function decodeOpenSimSeries(value: unknown): OpenSimSeries | null {
  const object = asObject(value);
  const name = identifier(object?.name);
  const values = finiteArray(object?.values);
  return name === null || values === null ? null : { name, values };
}

function decodeOpenSimChannel(value: unknown): OpenSimChannel | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const quantityId = identifier(object.quantity_id);
  const quantityVersion = text(object.quantity_version);
  const label = text(object.label);
  const description = text(object.description);
  const unit = text(object.unit);
  const frameId = identifier(object.frame_id);
  const signConvention = text(object.sign_convention);
  const transform = text(object.transform);
  const source = identifier(object.source);
  const values = finiteArray(object.values);
  if (
    quantityId === null ||
    quantityVersion === null ||
    label === null ||
    description === null ||
    unit === null ||
    frameId === null ||
    signConvention === null ||
    transform === null ||
    source === null ||
    values === null
  ) {
    return null;
  }
  return {
    quantity_id: quantityId,
    quantity_version: quantityVersion,
    label,
    description,
    unit,
    frame_id: frameId,
    sign_convention: signConvention,
    transform,
    source,
    values,
  };
}

function decodeOpenSimBody(value: unknown): OpenSimBodyView | null {
  const object = asObject(value);
  const name = identifier(object?.name);
  const parent = identifier(object?.parent);
  const mass = finite(object?.mass_kg);
  const scale = finiteArray(object?.scale_factors, 3);
  const offset = finiteArray(object?.parent_offset_m, 3);
  return name === null || parent === null || mass === null || scale === null || offset === null
    ? null
    : { name, parent, mass_kg: mass, scale_factors: scale, parent_offset_m: offset };
}

function decodeOpenSimCoordinate(value: unknown): OpenSimCoordinateView | null {
  const object = asObject(value);
  const name = identifier(object?.name);
  const unit = text(object?.unit);
  const range = finiteArray(object?.range_rad, 2);
  const defaultValue = finite(object?.native_default_rad);
  return name === null || unit === null || range === null || defaultValue === null
    ? null
    : { name, unit, range_rad: range, native_default_rad: defaultValue };
}

function decodeOpenSimMarker(value: unknown): OpenSimMarkerView | null {
  const object = asObject(value);
  const name = identifier(object?.name);
  const body = identifier(object?.body);
  const position = finiteArray(object?.local_position_m, 3);
  const weight = finite(object?.weight);
  return name === null || body === null || position === null || weight === null
    ? null
    : { name, body, local_position_m: position, weight };
}

function decodeOpenSimModel(value: unknown): OpenSimModelView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const schema = text(object.schema);
  const modelSha = digest(object.model_sha256);
  const scaledSha = digest(object.scaled_model_sha256);
  const engine = identifier(object.engine);
  const engineVersion = text(object.engine_version);
  const modelName = identifier(object.model_name);
  const bodies = list(object.bodies, decodeOpenSimBody);
  const coordinates = list(object.coordinates, decodeOpenSimCoordinate);
  const markers = list(object.markers, decodeOpenSimMarker);
  const metadata = digest(object.metadata_sha256);
  const claim = text(object.claim);
  if (
    schema === null ||
    modelSha === null ||
    scaledSha === null ||
    engine === null ||
    engineVersion === null ||
    modelName === null ||
    bodies === null ||
    coordinates === null ||
    markers === null ||
    metadata === null ||
    claim === null
  ) {
    return null;
  }
  return {
    schema,
    model_sha256: modelSha,
    scaled_model_sha256: scaledSha,
    engine,
    engine_version: engineVersion,
    model_name: modelName,
    bodies,
    coordinates,
    markers,
    metadata_sha256: metadata,
    claim,
  };
}

function decodeOpenSimMeasurement(value: unknown): OpenSimMeasurementView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const markers = textArray(object.markers);
  const body = identifier(object.body);
  const measured = finite(object.measured_distance_m);
  const scaled = finite(object.scaled_model_distance_m);
  const error = finite(object.error_m);
  if (
    name === null ||
    markers === null ||
    body === null ||
    measured === null ||
    scaled === null ||
    error === null
  ) {
    return null;
  }
  return {
    name,
    markers,
    body,
    measured_distance_m: measured,
    scaled_model_distance_m: scaled,
    error_m: error,
  };
}

function decodeOpenSimScaling(value: unknown): OpenSimScalingView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const method = text(object.method);
  const rawFactors = asObject(object.scale_factors);
  const measurements = list(object.measurements, decodeOpenSimMeasurement);
  const maxPair = finite(object.max_pair_error_m);
  const maxScale = finite(object.max_scale_factor_error);
  if (
    method === null ||
    rawFactors === null ||
    measurements === null ||
    maxPair === null ||
    maxScale === null
  ) {
    return null;
  }
  const scaleFactors: Record<string, readonly number[]> = {};
  for (const [key, item] of Object.entries(rawFactors)) {
    const factors = finiteArray(item, 3);
    if (identifier(key) === null || factors === null) {
      return null;
    }
    scaleFactors[key] = factors;
  }
  return {
    method,
    scale_factors: scaleFactors,
    measurements,
    max_pair_error_m: maxPair,
    max_scale_factor_error: maxScale,
  };
}

function decodeOpenSimIk(value: unknown): OpenSimIkView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const solver = text(object.solver);
  const accuracy = finite(object.accuracy);
  const markerWeights = numbers(object.marker_weights);
  const sampledRows = count(object.sampled_rows);
  const maxRms = finite(object.max_rms_marker_error_m);
  const maxMax = finite(object.max_max_marker_error_m);
  const nativeUnit = text(object.native_mot_angle_unit);
  const storedUnit = text(object.stored_angle_unit);
  const converted = bool(object.angles_converted_to_radians);
  if (
    solver === null ||
    accuracy === null ||
    markerWeights === null ||
    sampledRows === null ||
    maxRms === null ||
    maxMax === null ||
    nativeUnit === null ||
    storedUnit === null ||
    converted === null
  ) {
    return null;
  }
  return {
    solver,
    accuracy,
    marker_weights: markerWeights,
    sampled_rows: sampledRows,
    max_rms_marker_error_m: maxRms,
    max_max_marker_error_m: maxMax,
    native_mot_angle_unit: nativeUnit,
    stored_angle_unit: storedUnit,
    angles_converted_to_radians: converted,
  };
}

/** `GET /workspaces/{id}/runs/{run}/opensim` */
export function decodeOpenSimRunResponse(value: unknown): OpenSimRunResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const id = runId(object.run_id);
  const status = oneOf(["verified"] as const, object.status);
  const rows = count(object.rows);
  const period = finite(object.sample_period_s);
  const duration = finite(object.duration_s);
  const claim = text(object.claim);
  const limitations = textArray(object.limitations);
  const execution = nullable(object.execution_evidence_digest, digest);
  const derived = nullable(object.derived_evidence_digest, digest);
  const trajectory = digest(object.trajectory_sha256);
  const configuration = numbers(object.configuration);
  const model = decodeOpenSimModel(object.model);
  const scaling = decodeOpenSimScaling(object.scaling);
  const ik = decodeOpenSimIk(object.ik);
  const channels = list(object.channels, decodeOpenSimChannel);
  const series = list(object.series, decodeOpenSimSeries);
  if (
    id === null ||
    status === null ||
    rows === null ||
    period === null ||
    period <= 0 ||
    duration === null ||
    duration <= 0 ||
    claim === null ||
    limitations === null ||
    execution === undefined ||
    derived === undefined ||
    trajectory === null ||
    configuration === null ||
    model === null ||
    scaling === null ||
    ik === null ||
    channels === null ||
    series === null ||
    channels.some((channel) => channel.values.length !== rows) ||
    series.some((entry) => entry.values.length !== rows) ||
    new Set(series.map((entry) => entry.name)).size !== series.length
  ) {
    return null;
  }
  return {
    run_id: id,
    status,
    rows,
    sample_period_s: period,
    duration_s: duration,
    claim,
    limitations,
    execution_evidence_digest: execution,
    derived_evidence_digest: derived,
    trajectory_sha256: trajectory,
    configuration,
    model,
    scaling,
    ik,
    channels,
    series,
  };
}

// --- OpenSim inverse-dynamics read model --------------------------------------------------------

const INVERSE_DYNAMICS_CHANNELS = [
  "q.opensim.hip-flexion",
  "q.opensim.knee-flexion",
  "q.opensim.ankle-dorsiflexion",
  "q.opensim.id-hip-flexion-moment",
  "q.opensim.id-knee-flexion-moment",
  "q.opensim.id-ankle-dorsiflexion-moment",
  "q.opensim.id-hip-flexion-power",
  "q.opensim.id-knee-flexion-power",
  "q.opensim.id-ankle-dorsiflexion-power",
  "q.opensim.id-ground-reaction-force-x",
  "q.opensim.id-ground-reaction-force-y",
  "q.opensim.id-ground-reaction-force-z",
  "q.opensim.id-ground-reaction-torque-z",
  "q.opensim.id-total-kinetic-energy",
  "q.opensim.id-moment-verification-residual-max",
] as const;

function decodeOpenSimInverseDynamicsBody(value: unknown): OpenSimInverseDynamicsBodyView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const parent = identifier(object.parent);
  const mass = finite(object.mass_kg);
  const com = finiteArray(object.com_m, 3);
  const inertia = finiteArray(object.inertia_kg_m2, 3);
  const offset = finiteArray(object.parent_offset_m, 3);
  if (
    name === null ||
    parent === null ||
    mass === null ||
    com === null ||
    inertia === null ||
    offset === null
  ) {
    return null;
  }
  return {
    name,
    parent,
    mass_kg: mass,
    com_m: com,
    inertia_kg_m2: inertia,
    parent_offset_m: offset,
  };
}

function decodeOpenSimInverseDynamicsCoordinate(
  value: unknown,
): OpenSimInverseDynamicsCoordinateView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const joint = identifier(object.joint);
  const unit = text(object.unit);
  const range = finiteArray(object.range_rad, 2);
  const defaultValue = finite(object.native_default_rad);
  if (name === null || joint === null || unit === null || range === null || defaultValue === null) {
    return null;
  }
  return {
    name,
    joint,
    unit,
    range_rad: range,
    native_default_rad: defaultValue,
  };
}

function decodeOpenSimInverseDynamicsMarker(
  value: unknown,
): OpenSimInverseDynamicsMarkerView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const body = identifier(object.body);
  const position = finiteArray(object.local_position_m, 3);
  if (name === null || body === null || position === null) {
    return null;
  }
  return { name, body, local_position_m: position };
}

function decodeOpenSimInverseDynamicsModel(value: unknown): OpenSimInverseDynamicsModelView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const schema = text(object.schema);
  const modelSha = digest(object.model_sha256);
  const engine = identifier(object.engine);
  const engineVersion = text(object.engine_version);
  const modelName = identifier(object.model_name);
  const units = record(object.units, identifier, text);
  const frames = record(object.frames, identifier, text);
  const bodies = list(object.bodies, decodeOpenSimInverseDynamicsBody);
  const coordinates = list(object.coordinates, decodeOpenSimInverseDynamicsCoordinate);
  const markers = list(object.markers, decodeOpenSimInverseDynamicsMarker);
  const metadata = digest(object.metadata_sha256);
  const claim = text(object.claim);
  if (
    schema === null ||
    modelSha === null ||
    engine === null ||
    engineVersion === null ||
    modelName === null ||
    units === null ||
    frames === null ||
    bodies === null ||
    coordinates === null ||
    markers === null ||
    metadata === null ||
    claim === null ||
    bodies.length === 0 ||
    coordinates.length === 0
  ) {
    return null;
  }
  return {
    schema,
    model_sha256: modelSha,
    engine,
    engine_version: engineVersion,
    model_name: modelName,
    units,
    frames,
    bodies,
    coordinates,
    markers,
    metadata_sha256: metadata,
    claim,
  };
}

function decodeOpenSimInverseDynamicsKinematics(
  value: unknown,
): OpenSimInverseDynamicsKinematicsView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const format = text(object.format);
  const sampleRate = finite(object.sample_rate_hz);
  const rows = count(object.rows);
  const nativeUnit = text(object.native_angle_unit);
  const storedUnit = text(object.stored_angle_unit);
  const converted = bool(object.angles_converted_to_radians);
  const coordinates = textArray(object.coordinates);
  if (
    format === null ||
    sampleRate === null ||
    sampleRate <= 0 ||
    rows === null ||
    rows <= 0 ||
    nativeUnit === null ||
    storedUnit === null ||
    converted === null ||
    coordinates === null ||
    coordinates.length === 0
  ) {
    return null;
  }
  return {
    format,
    sample_rate_hz: sampleRate,
    rows,
    native_angle_unit: nativeUnit,
    stored_angle_unit: storedUnit,
    angles_converted_to_radians: converted,
    coordinates,
  };
}

function decodeOpenSimInverseDynamicsExternalLoads(
  value: unknown,
): OpenSimInverseDynamicsExternalLoadsView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const format = text(object.format);
  const xmlFile = text(object.xml_file);
  const dataFile = text(object.data_file);
  const name = identifier(object.name);
  const appliedToBody = identifier(object.applied_to_body);
  const forceFrame = identifier(object.force_expressed_in_body);
  const pointFrame = identifier(object.point_expressed_in_body);
  const forceIdentifier = identifier(object.force_identifier);
  const pointIdentifier = identifier(object.point_identifier);
  const torqueIdentifier = identifier(object.torque_identifier);
  const offset = finite(object.applied_cop_offset_x_m);
  const columns = textArray(object.columns);
  const units = record(object.units, identifier, text);
  if (
    format === null ||
    xmlFile === null ||
    dataFile === null ||
    name === null ||
    appliedToBody === null ||
    forceFrame === null ||
    pointFrame === null ||
    forceIdentifier === null ||
    pointIdentifier === null ||
    torqueIdentifier === null ||
    offset === null ||
    columns === null ||
    columns.length === 0 ||
    units === null
  ) {
    return null;
  }
  return {
    format,
    xml_file: xmlFile,
    data_file: dataFile,
    name,
    applied_to_body: appliedToBody,
    force_expressed_in_body: forceFrame,
    point_expressed_in_body: pointFrame,
    force_identifier: forceIdentifier,
    point_identifier: pointIdentifier,
    torque_identifier: torqueIdentifier,
    applied_cop_offset_x_m: offset,
    columns,
    units,
  };
}

function decodeOpenSimInverseDynamicsDifferentiation(
  value: unknown,
): OpenSimInverseDynamicsDifferentiationView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const method = text(object.method);
  const version = text(object.method_version);
  const filter = text(object.filter_policy);
  const period = finite(object.sample_period_s);
  if (method === null || version === null || filter === null || period === null || period <= 0) {
    return null;
  }
  return {
    method,
    method_version: version,
    filter_policy: filter,
    sample_period_s: period,
  };
}

function decodeOpenSimInverseDynamicsCalibration(
  value: unknown,
): OpenSimInverseDynamicsCalibrationView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const method = text(object.method);
  const version = text(object.method_version);
  const transform = text(object.transform);
  if (method === null || version === null || transform === null) {
    return null;
  }
  return { method, method_version: version, transform };
}

function decodeOpenSimInverseDynamicsSolver(
  value: unknown,
): OpenSimInverseDynamicsSolverView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const solver = text(object.solver);
  const precision = text(object.precision);
  const appliedLoads = text(object.applied_loads);
  const returned = text(object.returned_quantity);
  const boundary = text(object.claim_boundary);
  if (
    solver === null ||
    precision === null ||
    appliedLoads === null ||
    returned === null ||
    boundary === null
  ) {
    return null;
  }
  return {
    solver,
    precision,
    applied_loads: appliedLoads,
    returned_quantity: returned,
    claim_boundary: boundary,
  };
}

function decodeOpenSimInverseDynamicsSummary(
  value: unknown,
): OpenSimInverseDynamicsSummaryView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const moment = finite(object.moment_residual_max_nm);
  const sync = finite(object.synchronization_time_error_max_s);
  const kinetic = finite(object.kinetic_energy_max_j);
  if (moment === null || sync === null || kinetic === null) {
    return null;
  }
  return {
    moment_residual_max_nm: moment,
    synchronization_time_error_max_s: sync,
    kinetic_energy_max_j: kinetic,
  };
}

/** `GET /workspaces/{id}/runs/{run}/inverse-dynamics` */
export function decodeOpenSimInverseDynamicsRunResponse(
  value: unknown,
): OpenSimInverseDynamicsRunResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const id = runId(object.run_id);
  const status = oneOf(["verified"] as const, object.status);
  const rows = count(object.rows);
  const period = finite(object.sample_period_s);
  const duration = finite(object.duration_s);
  const claim = text(object.claim);
  const limitations = textArray(object.limitations);
  const execution = nullable(object.execution_evidence_digest, digest);
  const derived = nullable(object.derived_evidence_digest, digest);
  const trajectory = digest(object.trajectory_sha256);
  const configuration = numbers(object.configuration);
  const model = decodeOpenSimInverseDynamicsModel(object.model);
  const kinematics = decodeOpenSimInverseDynamicsKinematics(object.kinematics);
  const externalLoads = decodeOpenSimInverseDynamicsExternalLoads(object.external_loads);
  const differentiation = decodeOpenSimInverseDynamicsDifferentiation(object.differentiation);
  const calibration = decodeOpenSimInverseDynamicsCalibration(object.calibration);
  const solver = decodeOpenSimInverseDynamicsSolver(object.solver);
  const summary = decodeOpenSimInverseDynamicsSummary(object.summary);
  const channels = list(object.channels, decodeOpenSimChannel);
  const series = list(object.series, decodeOpenSimSeries);
  if (
    id === null ||
    status === null ||
    rows === null ||
    rows <= 0 ||
    period === null ||
    period <= 0 ||
    duration === null ||
    duration <= 0 ||
    claim === null ||
    limitations === null ||
    execution === undefined ||
    derived === undefined ||
    trajectory === null ||
    configuration === null ||
    model === null ||
    kinematics === null ||
    externalLoads === null ||
    differentiation === null ||
    calibration === null ||
    solver === null ||
    summary === null ||
    channels === null ||
    series === null ||
    channels.length !== INVERSE_DYNAMICS_CHANNELS.length ||
    channels.some((channel) => channel.values.length !== rows) ||
    series.some((entry) => entry.values.length !== rows) ||
    new Set(series.map((entry) => entry.name)).size !== series.length ||
    INVERSE_DYNAMICS_CHANNELS.some(
      (quantityId) => !channels.some((channel) => channel.quantity_id === quantityId),
    ) ||
    kinematics.rows !== rows ||
    Math.abs(kinematics.sample_rate_hz * period - 1) > 1e-6
  ) {
    return null;
  }
  return {
    run_id: id,
    status,
    rows,
    sample_period_s: period,
    duration_s: duration,
    claim,
    limitations,
    execution_evidence_digest: execution,
    derived_evidence_digest: derived,
    trajectory_sha256: trajectory,
    configuration,
    model,
    kinematics,
    external_loads: externalLoads,
    differentiation,
    calibration,
    solver,
    summary,
    channels,
    series,
  };
}

// --- OpenSim musculoskeletal read model --------------------------------------------------------

const MUSCULOSKELETAL_MUSCLES = [
  "hip_flexor",
  "hip_extensor",
  "knee_extensor",
  "knee_flexor",
  "ankle_plantarflexor",
  "ankle_dorsiflexor",
  "rectus_femoris",
  "gastrocnemius",
] as const;

const MUSCULOSKELETAL_CHANNELS: readonly string[] = [
  "q.opensim.ms-hip-flexion",
  "q.opensim.ms-knee-flexion",
  "q.opensim.ms-ankle-dorsiflexion",
  "q.opensim.ms-hip-net-moment",
  "q.opensim.ms-knee-net-moment",
  "q.opensim.ms-ankle-net-moment",
  ...MUSCULOSKELETAL_MUSCLES.map((name) => `q.opensim.ms-muscle-${name.replace(/_/g, "-")}-force`),
  ...MUSCULOSKELETAL_MUSCLES.map(
    (name) => `q.opensim.ms-muscle-${name.replace(/_/g, "-")}-activation`,
  ),
  ...["hip", "knee", "ankle"].flatMap((joint) => [
    `q.opensim.ms-${joint}-joint-reaction-fx`,
    `q.opensim.ms-${joint}-joint-reaction-fy`,
    `q.opensim.ms-${joint}-joint-reaction-moment-z`,
  ]),
  "q.opensim.ms-hip-reserve-generalized-force",
  "q.opensim.ms-knee-reserve-generalized-force",
  "q.opensim.ms-ankle-reserve-generalized-force",
  "q.opensim.ms-moment-balance-residual-max",
  "q.opensim.ms-kkt-optimality-residual-max",
  "q.opensim.ms-muscle-force-consistency-residual-max",
  "q.opensim.ms-muscle-geometry-residual-max",
  "q.opensim.ms-joint-reaction-force-residual-max",
  "q.opensim.ms-joint-reaction-moment-residual-max",
  "q.opensim.ms-reserve-fraction-max",
];

const MUSCULOSKELETAL_COORDINATES = [
  "hip_flexion",
  "knee_flexion",
  "ankle_dorsiflexion",
] as const;
const MUSCULOSKELETAL_BODIES = ["thigh", "shank", "foot"] as const;
const MUSCULOSKELETAL_MARKERS = [
  "hip",
  "knee_prox",
  "thigh_mid",
  "knee_dist",
  "ankle",
  "shank_mid",
  "toe",
  "heel",
] as const;
const MUSCULOSKELETAL_RESERVES = [
  { name: "reserve_hip_flexion", coordinate: "hip_flexion" },
  { name: "reserve_knee_flexion", coordinate: "knee_flexion" },
  { name: "reserve_ankle_dorsiflexion", coordinate: "ankle_dorsiflexion" },
] as const;
const MUSCULOSKELETAL_JOINTS = [
  { joint: "thigh_joint", coordinate: "hip_flexion" },
  { joint: "shank_joint", coordinate: "knee_flexion" },
  { joint: "foot_joint", coordinate: "ankle_dorsiflexion" },
] as const;

function musculoskeletalSeriesNames(): readonly string[] {
  const names: string[] = [];
  for (const name of MUSCULOSKELETAL_COORDINATES) {
    names.push(
      `coordinate.${name}.angle`,
      `coordinate.${name}.speed`,
      `coordinate.${name}.acceleration`,
      `joint.${name}.net_moment`,
      `joint.${name}.analytic_net_moment`,
      `joint.${name}.moment_balance_residual`,
    );
  }
  names.push(
    "kinetic.total",
    "external_force.x",
    "external_force.y",
    "external_force.z",
    "external_cop.x",
    "external_cop.y",
    "external_cop.z",
    "external_moment.x",
    "external_moment.y",
    "external_moment.z",
  );
  for (const body of MUSCULOSKELETAL_BODIES) {
    for (const axis of ["x", "y", "z"]) names.push(`body.${body}.origin.${axis}`);
  }
  for (const marker of MUSCULOSKELETAL_MARKERS) {
    for (const axis of ["x", "y", "z"]) names.push(`marker.${marker}.model.${axis}`);
  }
  for (const muscle of MUSCULOSKELETAL_MUSCLES) {
    names.push(
      `muscle.${muscle}.activation`,
      `muscle.${muscle}.force`,
      `muscle.${muscle}.force_oracle`,
      `muscle.${muscle}.force_model_residual`,
      `muscle.${muscle}.length`,
      `muscle.${muscle}.length_oracle`,
      `muscle.${muscle}.fiber_length`,
      `muscle.${muscle}.normalized_fiber_length`,
      `muscle.${muscle}.fiber_velocity`,
      `muscle.${muscle}.pennation_angle`,
      `muscle.${muscle}.fiber_force`,
      `muscle.${muscle}.active_fiber_force`,
      `muscle.${muscle}.passive_fiber_force`,
    );
    for (const coordinate of MUSCULOSKELETAL_COORDINATES) {
      names.push(`muscle.${muscle}.moment_arm.${coordinate}`);
    }
    for (const point of ["p1", "p2"]) {
      for (const axis of ["x", "y", "z"]) names.push(`muscle.${muscle}.path.${point}.${axis}`);
    }
  }
  for (const reserve of MUSCULOSKELETAL_RESERVES) {
    names.push(
      `reserve.${reserve.name}.control`,
      `reserve.${reserve.name}.generalized_force`,
      `reserve.${reserve.name}.fraction`,
    );
  }
  for (const joint of MUSCULOSKELETAL_JOINTS) {
    names.push(
      `joint.${joint.joint}.reaction.fx`,
      `joint.${joint.joint}.reaction.fy`,
      `joint.${joint.joint}.reaction.fz`,
      `joint.${joint.joint}.reaction.mx`,
      `joint.${joint.joint}.reaction.my`,
      `joint.${joint.joint}.reaction.mz`,
      `joint.${joint.joint}.reaction.px`,
      `joint.${joint.joint}.reaction.py`,
      `joint.${joint.joint}.reaction.pz`,
      `joint.${joint.joint}.reaction_oracle.fx`,
      `joint.${joint.joint}.reaction_oracle.fy`,
      `joint.${joint.joint}.reaction_oracle.mz`,
      `joint.${joint.joint}.reaction_residual.fx`,
      `joint.${joint.joint}.reaction_residual.fy`,
      `joint.${joint.joint}.reaction_residual.mz`,
    );
  }
  names.push(
    "diagnostics.moment_balance_residual",
    "diagnostics.kkt_residual",
    "diagnostics.muscle_force_consistency_residual",
    "diagnostics.muscle_geometry_residual",
    "diagnostics.joint_reaction_force_residual",
    "diagnostics.joint_reaction_moment_residual",
    "diagnostics.control_bound_violation",
    "diagnostics.moment_arm_rank",
    "diagnostics.moment_arm_condition_number",
    "diagnostics.reserve_fraction_max",
  );
  return names;
}

const MUSCULOSKELETAL_SERIES = musculoskeletalSeriesNames();
const EXPONENT_FACTOR_ID = "f.opensim.ms-activation-exponent";
const RESERVE_FACTOR_ID = "f.opensim.ms-reserve-optimal-force";
const ACTIVATION_EXPONENT_LOWER = 1.5;
const ACTIVATION_EXPONENT_UPPER = 3;
const RESERVE_OPTIMAL_FORCE_LOWER = 5;
const RESERVE_OPTIMAL_FORCE_UPPER = 35;

function decodeMusculoskeletalPathPoint(
  value: unknown,
): OpenSimMusculoskeletalPathPointView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const body = identifier(object.body);
  const location = finiteArray(object.location_m, 3);
  const role = object.role === undefined ? undefined : identifier(object.role);
  if (name === null || body === null || location === null || role === null) {
    return null;
  }
  return role === undefined
    ? { name, body, location_m: location }
    : { name, body, location_m: location, role };
}

function decodeMusculoskeletalMuscle(value: unknown): OpenSimMusculoskeletalMuscleView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const modelType = identifier(object.model_type);
  const pathPoints = list(object.path_points, decodeMusculoskeletalPathPoint);
  const fmax = finite(object.max_isometric_force_n);
  const lopt = finite(object.optimal_fiber_length_m);
  const slack = finite(object.tendon_slack_length_m);
  const pennation = finite(object.pennation_angle_at_optimal_rad);
  const vmax = finite(object.max_contraction_velocity_per_s);
  const minControl = finite(object.min_control);
  const maxControl = finite(object.max_control);
  const crosses = textArray(object.crosses_coordinates);
  if (
    name === null ||
    modelType === null ||
    pathPoints === null ||
    pathPoints.length !== 2 ||
    fmax === null ||
    fmax <= 0 ||
    lopt === null ||
    lopt <= 0 ||
    slack === null ||
    slack < 0 ||
    pennation === null ||
    vmax === null ||
    vmax <= 0 ||
    minControl === null ||
    maxControl === null ||
    maxControl <= minControl ||
    crosses === null
  ) {
    return null;
  }
  return {
    name,
    model_type: modelType,
    path_points: pathPoints,
    max_isometric_force_n: fmax,
    optimal_fiber_length_m: lopt,
    tendon_slack_length_m: slack,
    pennation_angle_at_optimal_rad: pennation,
    max_contraction_velocity_per_s: vmax,
    min_control: minControl,
    max_control: maxControl,
    crosses_coordinates: crosses,
  };
}

function decodeMusculoskeletalReserve(value: unknown): OpenSimMusculoskeletalReserveView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const name = identifier(object.name);
  const modelType = identifier(object.model_type);
  const coordinate = identifier(object.coordinate);
  const nominal = finite(object.declared_nominal_optimal_force_nm);
  const minControl = finite(object.min_control);
  const maxControl = finite(object.max_control);
  const meaning = text(object.meaning);
  if (
    name === null ||
    modelType === null ||
    coordinate === null ||
    nominal === null ||
    nominal <= 0 ||
    minControl === null ||
    maxControl === null ||
    maxControl <= minControl ||
    meaning === null
  ) {
    return null;
  }
  return {
    name,
    model_type: modelType,
    coordinate,
    declared_nominal_optimal_force_nm: nominal,
    min_control: minControl,
    max_control: maxControl,
    meaning,
  };
}

function decodeMethodView(value: unknown): OpenSimMethodView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const methodId = identifier(object.method_id);
  const methodVersion = text(object.method_version);
  const engineMethod = object.engine_method === undefined ? undefined : text(object.engine_method);
  if (methodId === null || methodVersion === null || engineMethod === null) {
    return null;
  }
  return engineMethod === undefined
    ? { method_id: methodId, method_version: methodVersion }
    : { method_id: methodId, method_version: methodVersion, engine_method: engineMethod };
}

function decodeMethodsView(value: unknown): OpenSimMusculoskeletalMethodsView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const force = decodeMethodView(object.muscle_force_estimation);
  const activation = decodeMethodView(object.muscle_activation_analysis);
  const reaction = decodeMethodView(object.joint_reaction_analysis);
  if (force === null || activation === null || reaction === null) {
    return null;
  }
  return {
    ...object,
    muscle_force_estimation: force,
    muscle_activation_analysis: activation,
    joint_reaction_analysis: reaction,
  };
}

function decodeMusculoskeletalClaims(value: unknown): OpenSimMusculoskeletalClaimsView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const executionClaim = text(object.execution_claim);
  const claimLimit = text(object.claim_limit);
  const estimatedVsMeasured = text(object.estimated_vs_measured);
  const limitations = textArray(object.limitations);
  if (
    executionClaim === null ||
    claimLimit === null ||
    estimatedVsMeasured === null ||
    limitations === null
  ) {
    return null;
  }
  return {
    execution_claim: executionClaim,
    claim_limit: claimLimit,
    estimated_vs_measured: estimatedVsMeasured,
    limitations,
  };
}

function decodeMusculoskeletalModel(value: unknown): OpenSimMusculoskeletalModelView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const schema = text(object.schema);
  const modelSha = digest(object.model_sha256);
  const engine = identifier(object.engine);
  const engineVersion = text(object.engine_version);
  const modelName = identifier(object.model_name);
  const units = record(object.units, identifier, text);
  const frames = record(object.frames, identifier, text);
  const bodies = list(object.bodies, decodeOpenSimInverseDynamicsBody);
  const coordinates = list(object.coordinates, decodeOpenSimInverseDynamicsCoordinate);
  const markers = list(object.markers, decodeOpenSimInverseDynamicsMarker);
  const muscles = list(object.muscles, decodeMusculoskeletalMuscle);
  const reserves = list(object.reserves, decodeMusculoskeletalReserve);
  const methods = decodeMethodsView(object.methods);
  const claims = decodeMusculoskeletalClaims(object.claims);
  const metadata = digest(object.metadata_sha256);
  const claim = text(object.claim);
  if (
    schema === null ||
    modelSha === null ||
    engine === null ||
    engineVersion === null ||
    modelName === null ||
    units === null ||
    frames === null ||
    bodies === null ||
    coordinates === null ||
    markers === null ||
    muscles === null ||
    reserves === null ||
    methods === null ||
    claims === null ||
    metadata === null ||
    claim === null ||
    bodies.length !== MUSCULOSKELETAL_BODIES.length ||
    coordinates.length !== MUSCULOSKELETAL_COORDINATES.length ||
    markers.length !== MUSCULOSKELETAL_MARKERS.length ||
    muscles.length !== MUSCULOSKELETAL_MUSCLES.length ||
    reserves.length !== MUSCULOSKELETAL_RESERVES.length ||
    muscles.some((muscle, index) => muscle.name !== MUSCULOSKELETAL_MUSCLES[index]) ||
    reserves.some(
      (reserve, index) =>
        reserve.name !== MUSCULOSKELETAL_RESERVES[index]?.name ||
        reserve.coordinate !== MUSCULOSKELETAL_RESERVES[index]?.coordinate,
    ) ||
    bodies.some((body, index) => body.name !== MUSCULOSKELETAL_BODIES[index]) ||
    coordinates.some(
      (coordinate, index) => coordinate.name !== MUSCULOSKELETAL_COORDINATES[index],
    ) ||
    markers.some((marker, index) => marker.name !== MUSCULOSKELETAL_MARKERS[index])
  ) {
    return null;
  }
  return {
    schema,
    model_sha256: modelSha,
    engine,
    engine_version: engineVersion,
    model_name: modelName,
    units,
    frames,
    bodies,
    coordinates,
    markers,
    muscles,
    reserves,
    methods,
    claims,
    metadata_sha256: metadata,
    claim,
  };
}

function decodeMusculoskeletalRecruitment(
  value: unknown,
): OpenSimMusculoskeletalRecruitmentView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const method = decodeMethodView(object.method);
  const exponent = finite(object.activation_exponent);
  const reserveForce = finite(object.reserve_optimal_force_nm);
  const objective = text(object.objective);
  const constraints = text(object.constraints);
  const optimizer = text(object.optimizer);
  const convergence = finite(object.convergence_criterion);
  const maxIterations = count(object.max_iterations);
  const muscleMin = finite(object.muscle_min_control);
  const muscleMax = finite(object.muscle_max_control);
  const reserveMin = finite(object.reserve_min_control);
  const reserveMax = finite(object.reserve_max_control);
  const muscleCount = count(object.muscle_count);
  const jointConstraints = count(object.joint_moment_constraints);
  const rank = count(object.moment_arm_rank);
  const nullspace = count(object.nullspace_dimension);
  const identifiability = text(object.identifiability);
  if (
    method === null ||
    exponent === null ||
    exponent < ACTIVATION_EXPONENT_LOWER ||
    exponent > ACTIVATION_EXPONENT_UPPER ||
    reserveForce === null ||
    reserveForce < RESERVE_OPTIMAL_FORCE_LOWER ||
    reserveForce > RESERVE_OPTIMAL_FORCE_UPPER ||
    objective === null ||
    constraints === null ||
    optimizer === null ||
    convergence === null ||
    maxIterations === null ||
    maxIterations <= 0 ||
    muscleMin === null ||
    muscleMax === null ||
    reserveMin === null ||
    reserveMax === null ||
    muscleCount === null ||
    muscleCount <= 0 ||
    jointConstraints === null ||
    jointConstraints <= 0 ||
    rank === null ||
    nullspace === null ||
    rank + nullspace !== muscleCount ||
    identifiability === null
  ) {
    return null;
  }
  return {
    method,
    activation_exponent: exponent,
    reserve_optimal_force_nm: reserveForce,
    objective,
    constraints,
    optimizer,
    convergence_criterion: convergence,
    max_iterations: maxIterations,
    muscle_min_control: muscleMin,
    muscle_max_control: muscleMax,
    reserve_min_control: reserveMin,
    reserve_max_control: reserveMax,
    muscle_count: muscleCount,
    joint_moment_constraints: jointConstraints,
    moment_arm_rank: rank,
    nullspace_dimension: nullspace,
    identifiability,
  };
}

function decodeMusculoskeletalSummary(value: unknown): OpenSimMusculoskeletalSummaryView | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const keys = [
    "moment_balance_residual_max_nm",
    "kkt_optimality_residual_max",
    "muscle_force_consistency_residual_max_n",
    "muscle_geometry_residual_max_m",
    "net_moment_oracle_residual_max_nm",
    "joint_reaction_force_residual_max_n",
    "joint_reaction_moment_residual_max_nm",
    "control_bound_violation_max",
    "reserve_fraction_max",
    "synchronization_time_error_max_s",
    "moment_arm_rank",
    "moment_arm_condition_number_min",
    "moment_arm_condition_number_max",
    "peak_muscle_force_n",
    "peak_activation",
    "peak_reserve_generalized_force_nm",
    "peak_hip_reaction_force_n",
    "peak_knee_reaction_force_n",
    "peak_ankle_reaction_force_n",
    "peak_hip_reaction_moment_nm",
    "peak_knee_reaction_moment_nm",
    "peak_ankle_reaction_moment_nm",
    "peak_kinetic_energy_j",
  ] as const;
  const decoded: Partial<Record<(typeof keys)[number], number>> = {};
  for (const key of keys) {
    const number = finite(object[key]);
    if (number === null) {
      return null;
    }
    decoded[key] = number;
  }
  return decoded as OpenSimMusculoskeletalSummaryView;
}

/** `GET /workspaces/{id}/runs/{run}/musculoskeletal` */
export function decodeOpenSimMusculoskeletalRunResponse(
  value: unknown,
): OpenSimMusculoskeletalRunResponse | null {
  const object = asObject(value);
  if (object === null) {
    return null;
  }
  const id = runId(object.run_id);
  const status = oneOf(["verified"] as const, object.status);
  const rows = count(object.rows);
  const period = finite(object.sample_period_s);
  const duration = finite(object.duration_s);
  const claim = text(object.claim);
  const limitations = textArray(object.limitations);
  const execution = nullable(object.execution_evidence_digest, digest);
  const derived = nullable(object.derived_evidence_digest, digest);
  const trajectory = digest(object.trajectory_sha256);
  const configuration = numbers(object.configuration);
  const model = decodeMusculoskeletalModel(object.model);
  const kinematics = decodeOpenSimInverseDynamicsKinematics(object.kinematics);
  const externalLoads = decodeOpenSimInverseDynamicsExternalLoads(object.external_loads);
  const differentiation = decodeOpenSimInverseDynamicsDifferentiation(object.differentiation);
  const calibration = decodeOpenSimInverseDynamicsCalibration(object.calibration);
  const methods = decodeMethodsView(object.methods);
  const recruitment = decodeMusculoskeletalRecruitment(object.recruitment);
  const summary = decodeMusculoskeletalSummary(object.summary);
  const channels = list(object.channels, decodeOpenSimChannel);
  const series = list(object.series, decodeOpenSimSeries);
  if (
    id === null ||
    status === null ||
    rows === null ||
    rows <= 0 ||
    period === null ||
    period <= 0 ||
    duration === null ||
    duration <= 0 ||
    claim === null ||
    limitations === null ||
    execution === undefined ||
    derived === undefined ||
    trajectory === null ||
    configuration === null ||
    model === null ||
    kinematics === null ||
    externalLoads === null ||
    differentiation === null ||
    calibration === null ||
    methods === null ||
    recruitment === null ||
    summary === null ||
    channels === null ||
    series === null ||
    channels.length !== MUSCULOSKELETAL_CHANNELS.length ||
    channels.some((channel) => channel.values.length !== rows) ||
    series.length !== MUSCULOSKELETAL_SERIES.length ||
    series.some((entry) => entry.values.length !== rows) ||
    new Set(series.map((entry) => entry.name)).size !== series.length ||
    MUSCULOSKELETAL_SERIES.some((name) => !series.some((entry) => entry.name === name)) ||
    Object.keys(configuration).length !== 2 ||
    configuration[EXPONENT_FACTOR_ID] !== recruitment.activation_exponent ||
    configuration[RESERVE_FACTOR_ID] !== recruitment.reserve_optimal_force_nm ||
    MUSCULOSKELETAL_CHANNELS.some(
      (quantityId) => !channels.some((channel) => channel.quantity_id === quantityId),
    ) ||
    kinematics.rows !== rows ||
    Math.abs(kinematics.sample_rate_hz * period - 1) > 1e-6
  ) {
    return null;
  }
  return {
    run_id: id,
    status,
    rows,
    sample_period_s: period,
    duration_s: duration,
    claim,
    limitations,
    execution_evidence_digest: execution,
    derived_evidence_digest: derived,
    trajectory_sha256: trajectory,
    configuration,
    model,
    kinematics,
    external_loads: externalLoads,
    differentiation,
    calibration,
    methods,
    recruitment,
    summary,
    channels,
    series,
  };
}

/** A preview is data, never a new source of commands or workspace handles. */
export function decodeExperiment(value: unknown): ExperimentPlan | null {
  const obj = asObject(value);
  if (!obj) return null;
  const hash = digest(obj.digest);
  const cases = count(obj.cases);
  const replicates = count(obj.replicates);
  const documents = list(obj.documents, item => {
    const d = asObject(item);
    if (!d) return null;
    const kind = identifier(d.kind);
    const id = identifier(d.identifier);
    const version = text(d.version);
    const sha = digest(d.semantic_digest);
    const raw = d.canonical_json;
    if (!kind || !id || !version || !sha || typeof raw !== "string" || raw.length > 2_000_000) return null;
    try { if (!asObject(JSON.parse(raw))) return null; } catch { return null; }
    return { kind, identifier: id, version, semantic_digest: sha, canonical_json: raw };
  });
  const instances = list(obj.instances, item => {
    const row = asObject(item);
    if (!row) return null;
    const ordinal = count(row.ordinal);
    const case_id = identifier(row.case_id);
    const replicate = count(row.replicate);
    const seed = identifier(row.seed);
    const environment = identifier(row.environment);
    const fingerprint = digest(row.fingerprint);
    const values = numbers(row.values);
    const units = record(row.units, identifier, text);
    const quantities = record(row.quantities, identifier, identifier);
    const exclusion = text(row.exclusion);
    const attempts = list(row.attempts, raw => {
      const a = asObject(raw);
      if (!a) return null;
      const state = oneOf([...RUN_PROGRESS_STATES, "queued", "preparing"] as const, a.state);
      const run_id = nullable(a.run_id, runId);
      const reason = text(a.reason);
      return state && run_id !== undefined && reason !== null ? { state, run_id, reason } : null;
    });
    if (ordinal === null || !case_id || replicate === null || !seed || !/^-?\d+$/.test(seed) ||
        !environment || !fingerprint || !values || !units || !quantities || exclusion === null ||
        !attempts || attempts.length > 8 || (exclusion && attempts.length) ||
        Object.keys(values).some(k => !units[k] || !quantities[k])) return null;
    return { ordinal, case_id, replicate, seed, environment, fingerprint, values, units, quantities, exclusion, attempts };
  });
  if (!hash || !cases || !replicates || !documents || !instances?.length || instances.length > 128 ||
      instances.some((row, index) => row.ordinal !== index || row.replicate >= replicates) ||
      new Set(instances.map(r => r.case_id)).size !== cases ||
      ["study", "realization", "benchmark"].some(k => documents.filter(d => d.kind === k).length !== 1)) return null;
  return { digest: hash, cases, replicates, documents, instances };
}
