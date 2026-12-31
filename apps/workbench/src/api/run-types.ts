/**
 * The accepted `/api/v1/workspaces/{id}/studies` and `/runs` read models, as the frontend sees
 * them.
 *
 * Runs are planned, admitted, executed, sealed, normalized, verified and assessed by the
 * application's run service (`python/src/dynamisbench/pipeline`), in the isolated worker the
 * execution boundary supervises. The workbench only *asks*: it sends a study identifier and a
 * configuration in canonical units, and renders what the service answered — including its
 * refusals. Every run read is re-verified from sealed evidence by the service on every request;
 * a run that does not verify is answered as `rejected` with its reasons, never as data.
 *
 * Field names are exactly as they travel; vocabularies are restated as `as const` tuples and
 * reviewed against the server's `Literal` types in `dynamisbench/api/runs.py`.
 */

/** How the workbench presents a factor's canonical value (presentation only). */
export const FACTOR_DISPLAYS = ["degree", "millisecond", "newton-metre", "second", "unitless"] as const;
export type FactorDisplay = (typeof FACTOR_DISPLAYS)[number];

export interface CatalogueFactor {
  readonly factor_id: string;
  readonly label: string;
  readonly quantity_id: string;
  /** The canonical unit of the value sent and stored (`1` for radians and gains). */
  readonly unit: string;
  readonly lower: number;
  readonly upper: number;
  readonly nominal: number;
  readonly display: FactorDisplay;
  /** When not empty, the only admissible values, exactly as they must be sent. */
  readonly choices: readonly number[];
}

export interface CatalogueStudy {
  readonly study_id: string;
  readonly version: string;
  readonly label: string;
  readonly research_question: string;
  readonly realization: { readonly identifier: string; readonly version: string; readonly label: string };
  readonly platform: string;
  readonly environment: string;
  readonly executable: boolean;
  readonly reason: string;
  readonly factors: readonly CatalogueFactor[];
  readonly presets: Readonly<Record<string, Readonly<Record<string, number>>>>;
  readonly limitations: readonly string[];
}

/** `GET /workspaces/{id}/studies` */
export interface StudyCatalogueResponse {
  readonly studies: readonly CatalogueStudy[];
  readonly invalid_documents: number;
}

/** What the workbench asks for: a study and a configuration in canonical units. */
export interface RunConfigurationRequest {
  readonly study_id: string;
  readonly case_id: string;
  readonly values: Readonly<Record<string, number>>;
}

export interface RunRefusal {
  readonly code: string;
  readonly message: string;
}

export interface DefinitionIdentity {
  readonly identifier: string;
  readonly version: string;
  readonly semantic_digest: string;
}

export interface AdapterIdentity {
  readonly adapter_id: string;
  readonly adapter_version: string;
  readonly implementation_digest: string | null;
  readonly engine: string | null;
  readonly engine_version: string | null;
  readonly python_version: string | null;
  readonly platform: string | null;
  readonly dependency_closure_digest: string | null;
}

/** `POST /workspaces/{id}/runs/preflight` */
export interface PreflightResponse {
  readonly decision: "ready" | "refused";
  readonly refusals: readonly RunRefusal[];
  readonly request_digest: string | null;
  readonly execution_fingerprint: string;
  readonly study: DefinitionIdentity;
  readonly definitions: Readonly<Record<string, DefinitionIdentity>>;
  readonly configuration: Readonly<Record<string, number>>;
  readonly adapter: AdapterIdentity;
  readonly timeout_seconds: number;
}

/** The pipeline states a run of this session passes through (operator information). */
export const RUN_PROGRESS_STATES = [
  "planning",
  "preflight",
  "starting",
  "running",
  "canceling",
  "sealing",
  "deriving",
  "completed",
  "failed",
  "refused",
  "canceled",
  "timed_out",
  "error",
] as const;
export type RunProgressState = (typeof RUN_PROGRESS_STATES)[number];

/** `POST /runs`, `GET /runs/{run}/progress`, `POST /runs/{run}/cancel` */
export interface RunProgressResponse {
  readonly run_id: string;
  readonly study_id: string;
  readonly case_id: string;
  readonly configuration: Readonly<Record<string, number>>;
  readonly state: RunProgressState;
  readonly active: boolean;
  readonly lifecycle: readonly string[];
  readonly refusals: readonly RunRefusal[];
  readonly message: string;
  readonly execution_evidence_digest: string | null;
  readonly derived_evidence_digest: string | null;
  readonly derived_outcome: string | null;
  readonly elapsed_s: number;
}

/** What reading a sealed run established, or the progress state of an unsealed one. */
export const RUN_READ_STATUSES = ["verified", "failed", "rejected", "incomplete"] as const;
export type RunReadStatus = (typeof RUN_READ_STATUSES)[number];
export type RunStatus = RunReadStatus | RunProgressState;

export interface OutcomeCounts {
  readonly pass: number;
  readonly fail: number;
  readonly not_evaluated: number;
  readonly reported: number;
}

export interface RunEntry {
  readonly run_id: string;
  readonly status: RunStatus;
  readonly reasons: readonly string[];
  readonly case_id: string;
  readonly configuration: Readonly<Record<string, number>>;
  readonly realization_id?: string | null;
  readonly progress: RunProgressResponse | null;
  readonly execution_evidence_digest: string | null;
  readonly derived_evidence_digest: string | null;
  readonly trajectory_sha256: string | null;
  readonly completed: boolean | null;
  readonly timestep_s: number | null;
  readonly duration_s: number | null;
  readonly frame_count: number | null;
  /** The adapter's predeclared checks of the repetition. */
  readonly checks: OutcomeCounts;
  /** The benchmark metrics, assessed against the release's criteria. */
  readonly metrics: OutcomeCounts;
  /** The independent numerical verification of the canonical series. */
  readonly verification: OutcomeCounts;
}

/** `GET /workspaces/{id}/runs` */
export interface RunListResponse {
  readonly runs: readonly RunEntry[];
}

export interface BundleFile {
  readonly path: string;
  readonly sha256: string;
  readonly size_bytes: number;
}

export interface BundleVerification {
  readonly valid: boolean;
  readonly defects: readonly string[];
  readonly run_id: string | null;
  readonly outcome: string | null;
  readonly evidence_digest: string | null;
  readonly files: readonly BundleFile[];
}

export interface VerificationCheckView {
  readonly check_id: string;
  readonly category: string;
  readonly label: string;
  readonly method: string;
  readonly unit: string;
  readonly value: number | null;
  readonly tolerance: number | null;
  readonly status: string;
  readonly detail: string;
}

/** One sample of the RES-569 first canonical quantity slice (time in seconds). */
export interface CanonicalTraceSample {
  readonly t: number;
  readonly value: number;
}

/** The one canonical quantity trace published with its unit, frame, sign and transform provenance. */
export interface CanonicalTraceView {
  readonly quantity_id: string;
  readonly quantity_version: string;
  readonly label: string;
  readonly description: string;
  readonly unit: string;
  readonly frame_id: string;
  readonly sign_convention: string;
  readonly sampling_kind: string;
  readonly time_basis: string;
  readonly transform: string;
  readonly source: string;
  readonly rows: number;
  readonly series_sha256: string;
  readonly catalogue_schema: string;
  readonly native_samples_sha256: string;
  readonly claim: string;
  readonly limitations: readonly string[];
  readonly samples: readonly CanonicalTraceSample[];
}

export interface MetricView {
  readonly metric_id: string;
  readonly quantity_id: string;
  readonly label: string;
  readonly description: string;
  readonly aggregation: string;
  readonly unit: string;
  readonly value: number | null;
  readonly operator: string | null;
  readonly threshold: number | null;
  readonly status: string;
}

/**
 * The provenance record of a derived bundle, as far as the workbench reads it. The full record
 * stays in the sealed bundle; these are the links the Evidence folio draws.
 */
export interface ProvenanceView {
  readonly execution_run_id: string;
  readonly execution_evidence_digest: string;
  readonly execution_outcome: string;
  readonly native: Readonly<Record<string, string>>;
  readonly source_documents: Readonly<Record<string, string>>;
  readonly definitions: Readonly<Record<string, DefinitionIdentity>>;
  readonly execution_fingerprint: string;
  readonly input_manifest_digest: string;
  readonly preflight_request_digest: string | null;
  readonly adapter: {
    readonly adapter_id: string;
    readonly adapter_version: string;
    readonly engine: string;
    readonly engine_version: string;
    readonly implementation_digest: string | null;
  };
  readonly trajectory_sha256: string | null;
  readonly canonical: Readonly<Record<string, string>>;
  readonly derivation_implementation: Readonly<Record<string, string>>;
  readonly claim: string;
}

/** One of the adapter's predeclared checks of the repetition, as the assessment sealed it. */
export interface AdapterCheckView {
  readonly criterion_id: string;
  readonly group: string;
  readonly label: string;
  readonly unit: string;
  readonly bound: string;
  readonly rationale: string;
  readonly value: number | null;
  readonly status: string;
}

/** `GET /workspaces/{id}/runs/{run}/evidence` */
export interface RunEvidenceResponse {
  readonly experiment?: { plan_digest:string; ordinal:number; replicate:number; attempt:number; seed:string };
  readonly study?: DefinitionIdentity;
  readonly run_id: string;
  readonly status: RunReadStatus;
  readonly reasons: readonly string[];
  readonly execution: BundleVerification;
  readonly derived: BundleVerification;
  readonly case_id: string | null;
  readonly configuration: Readonly<Record<string, number>>;
  readonly failure: string | null;
  readonly provenance: ProvenanceView | null;
  readonly verification: readonly VerificationCheckView[];
  readonly metrics: readonly MetricView[];
  readonly adapter_checks: readonly AdapterCheckView[];
  readonly claim: string | null;
  readonly canonical_trace?: CanonicalTraceView | null;
}

export interface OpenSimSeries {
  readonly name: string;
  readonly values: readonly number[];
}

export interface OpenSimChannel {
  readonly quantity_id: string;
  readonly quantity_version: string;
  readonly label: string;
  readonly description: string;
  readonly unit: string;
  readonly frame_id: string;
  readonly sign_convention: string;
  readonly transform: string;
  readonly source: string;
  readonly values: readonly number[];
}

export interface OpenSimBodyView {
  readonly name: string;
  readonly parent: string;
  readonly mass_kg: number;
  readonly scale_factors: readonly number[];
  readonly parent_offset_m: readonly number[];
}

export interface OpenSimCoordinateView {
  readonly name: string;
  readonly unit: string;
  readonly range_rad: readonly number[];
  readonly native_default_rad: number;
}

export interface OpenSimMarkerView {
  readonly name: string;
  readonly body: string;
  readonly local_position_m: readonly number[];
  readonly weight: number;
}

export interface OpenSimModelView {
  readonly schema: string;
  readonly model_sha256: string;
  readonly scaled_model_sha256: string;
  readonly engine: string;
  readonly engine_version: string;
  readonly model_name: string;
  readonly bodies: readonly OpenSimBodyView[];
  readonly coordinates: readonly OpenSimCoordinateView[];
  readonly markers: readonly OpenSimMarkerView[];
  readonly metadata_sha256: string;
  readonly claim: string;
}

export interface OpenSimMeasurementView {
  readonly name: string;
  readonly markers: readonly string[];
  readonly body: string;
  readonly measured_distance_m: number;
  readonly scaled_model_distance_m: number;
  readonly error_m: number;
}

export interface OpenSimScalingView {
  readonly method: string;
  readonly scale_factors: Readonly<Record<string, readonly number[]>>;
  readonly measurements: readonly OpenSimMeasurementView[];
  readonly max_pair_error_m: number;
  readonly max_scale_factor_error: number;
}

export interface OpenSimIkView {
  readonly solver: string;
  readonly accuracy: number;
  readonly marker_weights: Readonly<Record<string, number>>;
  readonly sampled_rows: number;
  readonly max_rms_marker_error_m: number;
  readonly max_max_marker_error_m: number;
  readonly native_mot_angle_unit: string;
  readonly stored_angle_unit: string;
  readonly angles_converted_to_radians: boolean;
}

/** `GET /workspaces/{id}/runs/{run}/opensim` */
export interface OpenSimRunResponse {
  readonly run_id: string;
  readonly status: "verified";
  readonly rows: number;
  readonly sample_period_s: number;
  readonly duration_s: number;
  readonly claim: string;
  readonly limitations: readonly string[];
  readonly execution_evidence_digest: string | null;
  readonly derived_evidence_digest: string | null;
  readonly trajectory_sha256: string;
  readonly configuration: Readonly<Record<string, number>>;
  readonly model: OpenSimModelView;
  readonly scaling: OpenSimScalingView;
  readonly ik: OpenSimIkView;
  readonly channels: readonly OpenSimChannel[];
  readonly series: readonly OpenSimSeries[];
}

export interface OpenSimInverseDynamicsBodyView {
  readonly name: string;
  readonly parent: string;
  readonly mass_kg: number;
  readonly com_m: readonly number[];
  readonly inertia_kg_m2: readonly number[];
  readonly parent_offset_m: readonly number[];
}

export interface OpenSimInverseDynamicsCoordinateView {
  readonly name: string;
  readonly joint: string;
  readonly unit: string;
  readonly range_rad: readonly number[];
  readonly native_default_rad: number;
}

export interface OpenSimInverseDynamicsMarkerView {
  readonly name: string;
  readonly body: string;
  readonly local_position_m: readonly number[];
}

export interface OpenSimInverseDynamicsModelView {
  readonly schema: string;
  readonly model_sha256: string;
  readonly engine: string;
  readonly engine_version: string;
  readonly model_name: string;
  readonly units: Readonly<Record<string, string>>;
  readonly frames: Readonly<Record<string, string>>;
  readonly bodies: readonly OpenSimInverseDynamicsBodyView[];
  readonly coordinates: readonly OpenSimInverseDynamicsCoordinateView[];
  readonly markers: readonly OpenSimInverseDynamicsMarkerView[];
  readonly metadata_sha256: string;
  readonly claim: string;
}

export interface OpenSimInverseDynamicsKinematicsView {
  readonly format: string;
  readonly sample_rate_hz: number;
  readonly rows: number;
  readonly native_angle_unit: string;
  readonly stored_angle_unit: string;
  readonly angles_converted_to_radians: boolean;
  readonly coordinates: readonly string[];
}

export interface OpenSimInverseDynamicsExternalLoadsView {
  readonly format: string;
  readonly xml_file: string;
  readonly data_file: string;
  readonly name: string;
  readonly applied_to_body: string;
  readonly force_expressed_in_body: string;
  readonly point_expressed_in_body: string;
  readonly force_identifier: string;
  readonly point_identifier: string;
  readonly torque_identifier: string;
  readonly applied_cop_offset_x_m: number;
  readonly columns: readonly string[];
  readonly units: Readonly<Record<string, string>>;
}

export interface OpenSimInverseDynamicsDifferentiationView {
  readonly method: string;
  readonly method_version: string;
  readonly filter_policy: string;
  readonly sample_period_s: number;
}

export interface OpenSimInverseDynamicsCalibrationView {
  readonly method: string;
  readonly method_version: string;
  readonly transform: string;
}

export interface OpenSimInverseDynamicsSolverView {
  readonly solver: string;
  readonly precision: string;
  readonly applied_loads: string;
  readonly returned_quantity: string;
  readonly claim_boundary: string;
}

export interface OpenSimInverseDynamicsSummaryView {
  readonly moment_residual_max_nm: number;
  readonly synchronization_time_error_max_s: number;
  readonly kinetic_energy_max_j: number;
}

/** `GET /workspaces/{id}/runs/{run}/inverse-dynamics` */
export interface OpenSimInverseDynamicsRunResponse {
  readonly run_id: string;
  readonly status: "verified";
  readonly rows: number;
  readonly sample_period_s: number;
  readonly duration_s: number;
  readonly claim: string;
  readonly limitations: readonly string[];
  readonly execution_evidence_digest: string | null;
  readonly derived_evidence_digest: string | null;
  readonly trajectory_sha256: string;
  readonly configuration: Readonly<Record<string, number>>;
  readonly model: OpenSimInverseDynamicsModelView;
  readonly kinematics: OpenSimInverseDynamicsKinematicsView;
  readonly external_loads: OpenSimInverseDynamicsExternalLoadsView;
  readonly differentiation: OpenSimInverseDynamicsDifferentiationView;
  readonly calibration: OpenSimInverseDynamicsCalibrationView;
  readonly solver: OpenSimInverseDynamicsSolverView;
  readonly summary: OpenSimInverseDynamicsSummaryView;
  readonly channels: readonly OpenSimChannel[];
  readonly series: readonly OpenSimSeries[];
}

export interface OpenSimMusculoskeletalPathPointView {
  readonly name: string;
  readonly body: string;
  readonly location_m: readonly number[];
  readonly role?: string;
}

export interface OpenSimMusculoskeletalMuscleView {
  readonly name: string;
  readonly model_type: string;
  readonly path_points: readonly OpenSimMusculoskeletalPathPointView[];
  readonly max_isometric_force_n: number;
  readonly optimal_fiber_length_m: number;
  readonly tendon_slack_length_m: number;
  readonly pennation_angle_at_optimal_rad: number;
  readonly max_contraction_velocity_per_s: number;
  readonly min_control: number;
  readonly max_control: number;
  readonly crosses_coordinates: readonly string[];
}

export interface OpenSimMusculoskeletalReserveView {
  readonly name: string;
  readonly model_type: string;
  readonly coordinate: string;
  readonly declared_nominal_optimal_force_nm: number;
  readonly min_control: number;
  readonly max_control: number;
  readonly meaning: string;
}

export interface OpenSimMethodView {
  readonly method_id: string;
  readonly method_version: string;
  readonly engine_method?: string;
}

export interface OpenSimMusculoskeletalMethodsView {
  readonly muscle_force_estimation: OpenSimMethodView;
  readonly muscle_activation_analysis: OpenSimMethodView;
  readonly joint_reaction_analysis: OpenSimMethodView;
  readonly [key: string]: unknown;
}

export interface OpenSimMusculoskeletalClaimsView {
  readonly execution_claim: string;
  readonly claim_limit: string;
  readonly estimated_vs_measured: string;
  readonly limitations: readonly string[];
}

export interface OpenSimMusculoskeletalModelView {
  readonly schema: string;
  readonly model_sha256: string;
  readonly engine: string;
  readonly engine_version: string;
  readonly model_name: string;
  readonly units: Readonly<Record<string, string>>;
  readonly frames: Readonly<Record<string, string>>;
  readonly bodies: readonly OpenSimInverseDynamicsBodyView[];
  readonly coordinates: readonly OpenSimInverseDynamicsCoordinateView[];
  readonly markers: readonly OpenSimInverseDynamicsMarkerView[];
  readonly muscles: readonly OpenSimMusculoskeletalMuscleView[];
  readonly reserves: readonly OpenSimMusculoskeletalReserveView[];
  readonly methods: OpenSimMusculoskeletalMethodsView;
  readonly claims: OpenSimMusculoskeletalClaimsView;
  readonly metadata_sha256: string;
  readonly claim: string;
}

export interface OpenSimMusculoskeletalRecruitmentView {
  readonly method: OpenSimMethodView;
  readonly activation_exponent: number;
  readonly reserve_optimal_force_nm: number;
  readonly objective: string;
  readonly constraints: string;
  readonly optimizer: string;
  readonly convergence_criterion: number;
  readonly max_iterations: number;
  readonly muscle_min_control: number;
  readonly muscle_max_control: number;
  readonly reserve_min_control: number;
  readonly reserve_max_control: number;
  readonly muscle_count: number;
  readonly joint_moment_constraints: number;
  readonly moment_arm_rank: number;
  readonly nullspace_dimension: number;
  readonly identifiability: string;
}

export interface OpenSimMusculoskeletalSummaryView {
  readonly moment_balance_residual_max_nm: number;
  readonly kkt_optimality_residual_max: number;
  readonly muscle_force_consistency_residual_max_n: number;
  readonly muscle_geometry_residual_max_m: number;
  readonly net_moment_oracle_residual_max_nm: number;
  readonly joint_reaction_force_residual_max_n: number;
  readonly joint_reaction_moment_residual_max_nm: number;
  readonly control_bound_violation_max: number;
  readonly reserve_fraction_max: number;
  readonly synchronization_time_error_max_s: number;
  readonly moment_arm_rank: number;
  readonly moment_arm_condition_number_min: number;
  readonly moment_arm_condition_number_max: number;
  readonly peak_muscle_force_n: number;
  readonly peak_activation: number;
  readonly peak_reserve_generalized_force_nm: number;
  readonly peak_hip_reaction_force_n: number;
  readonly peak_knee_reaction_force_n: number;
  readonly peak_ankle_reaction_force_n: number;
  readonly peak_hip_reaction_moment_nm: number;
  readonly peak_knee_reaction_moment_nm: number;
  readonly peak_ankle_reaction_moment_nm: number;
  readonly peak_kinetic_energy_j: number;
}

/** `GET /workspaces/{id}/runs/{run}/musculoskeletal` */
export interface OpenSimMusculoskeletalRunResponse {
  readonly run_id: string;
  readonly status: "verified";
  readonly rows: number;
  readonly sample_period_s: number;
  readonly duration_s: number;
  readonly claim: string;
  readonly limitations: readonly string[];
  readonly execution_evidence_digest: string | null;
  readonly derived_evidence_digest: string | null;
  readonly trajectory_sha256: string;
  readonly configuration: Readonly<Record<string, number>>;
  readonly model: OpenSimMusculoskeletalModelView;
  readonly kinematics: OpenSimInverseDynamicsKinematicsView;
  readonly external_loads: OpenSimInverseDynamicsExternalLoadsView;
  readonly differentiation: OpenSimInverseDynamicsDifferentiationView;
  readonly calibration: OpenSimInverseDynamicsCalibrationView;
  readonly methods: OpenSimMusculoskeletalMethodsView;
  readonly recruitment: OpenSimMusculoskeletalRecruitmentView;
  readonly summary: OpenSimMusculoskeletalSummaryView;
  readonly channels: readonly OpenSimChannel[];
  readonly series: readonly OpenSimSeries[];
}

export type ExperimentCommand =
  | { action: "preview"; study_id: string; axes: string[] }
  | { action: "start"; study_id: string; axes: string[]; digest: string }
  | { action: "status"; digest: string }
  | { action: "cancel" | "retry"; digest: string; ordinal: number; attempt: number };

export interface ExperimentPlan {
  digest: string;
  cases: number;
  replicates: number;
  documents: (DefinitionIdentity & { kind: string; canonical_json: string })[];
  instances: {
    ordinal: number;
    case_id: string;
    replicate: number;
    seed: string;
    environment: string;
    fingerprint: string;
    values: Record<string, number>;
    units: Record<string, string>;
    quantities: Record<string, string>;
    exclusion: string;
    attempts: { state: RunProgressState | "queued" | "preparing"; run_id: string | null; reason: string }[];
  }[];
}
