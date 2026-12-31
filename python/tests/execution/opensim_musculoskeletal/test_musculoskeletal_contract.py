"""Engine-free contract, authority, model-subset and oracle tests for the musculoskeletal slice."""

from __future__ import annotations

import math

import pytest

from dynamisbench.adapters.opensim.musculoskeletal import (
    analytic,
    case,
    contract,
    fixture,
    model_subset,
    model_xml,
    pins,
)


def test_packaged_assets_are_exactly_the_contract_pins() -> None:
    contract.verify_package_assets()
    assert len(contract.ASSET_SHA256) == 5
    assert contract.model_bytes() == model_xml.muscle_model_bytes()
    summary = model_subset.validate_model_xml(contract.model_bytes())
    assert summary.body_names == fixture.BODY_NAMES
    assert summary.joint_names == ("thigh_joint", "shank_joint", "foot_joint")
    assert summary.coordinate_names == fixture.COORDINATE_NAMES
    assert summary.marker_names == fixture.MARKER_NAMES
    assert summary.muscle_names == fixture.MUSCLE_NAMES
    assert summary.reserve_names == fixture.RESERVE_NAMES


def test_pinned_semantic_authority_matches_the_case_definitions() -> None:
    observed = case.authority_digests()
    assert observed == {
        "benchmark": pins.BENCHMARK_SEMANTIC_DIGEST.hex,
        "scenario": pins.SCENARIO_SEMANTIC_DIGEST.hex,
        "realization": pins.REALIZATION_SEMANTIC_DIGEST.hex,
        "system_under_test": pins.SUT_SEMANTIC_DIGEST.hex,
        **{
            f"environment_{tag.replace('-', '_')}": pins.ENVIRONMENT_SEMANTIC_DIGESTS[tag].hex
            for tag in pins.ENVIRONMENT_SEMANTIC_DIGESTS
        },
    }
    assert pins.ADAPTER_ID == "dynamisbench.opensim.musculoskeletal"
    assert [capability.value for capability in pins.CAPABILITIES] == ["analysis"]
    assert pins.platform_tag() in {"windows-x86-64", "linux-x86-64"}
    platform = pins.platform_tag()
    assert pins.environment_id_for(platform) == f"env.opensim.musculoskeletal.{platform}"
    assert (
        pins.environment_semantic_digest_for(platform)
        == pins.ENVIRONMENT_SEMANTIC_DIGESTS[platform]
    )


def test_definitions_declare_distinct_methods_and_claim_ceiling() -> None:
    benchmark = case.benchmark_release()
    realization = case.realization_definition()
    assert realization.capabilities[0].capability.value == "analysis"
    metadata = fixture.metadata_object()
    methods = metadata["musculoskeletal_model"]
    ids = {entry["method_id"] for entry in fixture.METHODS.values()}
    assert len(ids) == 3
    assert fixture.METHODS["muscle_force_estimation"]["method_version"] == "1.0.0"
    assert fixture.METHODS["muscle_activation_analysis"]["method_version"] == "1.0.0"
    assert fixture.METHODS["joint_reaction_analysis"]["method_version"] == "1.0.0"
    assert "estimated" in contract.EXECUTION_CLAIM
    assert "not measured" in contract.EXECUTION_CLAIM
    assert "not net joint moments" in contract.EXECUTION_CLAIM
    assert "no measured" in contract.CLAIM_LIMIT
    assert metadata["load_and_coordinate_conventions"]["estimated_vs_measured"]
    assert methods["recruitment_assumptions"]["identifiability"]
    assert "null space" in methods["recruitment_assumptions"]["identifiability"]
    assert "underdetermined" in methods["recruitment_assumptions"]["identifiability"]
    # Net joint moments are declared separately from estimated muscle forces and joint reactions.
    quantities = {str(item.quantity_id): item for item in benchmark.quantities}
    net_moment = quantities["q.opensim.ms-hip-net-moment"].description.lower()
    force = quantities["q.opensim.ms-muscle-hip-flexor-force"].description.lower()
    reaction = quantities["q.opensim.ms-hip-joint-reaction-fx"].description.lower()
    assert "not a muscle force" in net_moment
    assert "not measured force" in force and "not a net joint moment" in force
    assert "not a measured joint contact force" in reaction
    # The factor quantities are declared in the benchmark but not published canonical outputs.
    assert "q.opensim.ms-activation-exponent" in quantities
    assert "q.opensim.ms-reserve-optimal-force" in quantities
    assert "q.opensim.ms-activation-exponent" not in case.PUBLISHED_QUANTITY_IDS
    assert "q.opensim.ms-reserve-optimal-force" not in case.PUBLISHED_QUANTITY_IDS
    assert len(case.PUBLISHED_QUANTITY_IDS) == len(set(case.PUBLISHED_QUANTITY_IDS))


def test_configuration_validation_and_presets() -> None:
    nominal = case.configuration_from_values(
        {
            "f.opensim.ms-activation-exponent": 2.0,
            "f.opensim.ms-reserve-optimal-force": 20.0,
        }
    )
    assert nominal.activation_exponent == 2.0
    assert nominal.reserve_optimal_force_nm == 20.0
    assert nominal.as_json_object() == {
        "activation_exponent": 2.0,
        "reserve_optimal_force_nm": 20.0,
    }
    for case_id, values in {
        "nominal": {
            "f.opensim.ms-activation-exponent": 2.0,
            "f.opensim.ms-reserve-optimal-force": 20.0,
        },
        "low-exponent": {
            "f.opensim.ms-activation-exponent": 1.75,
            "f.opensim.ms-reserve-optimal-force": 20.0,
        },
        "high-exponent": {
            "f.opensim.ms-activation-exponent": 3.0,
            "f.opensim.ms-reserve-optimal-force": 20.0,
        },
        "limited": {
            "f.opensim.ms-activation-exponent": 2.0,
            "f.opensim.ms-reserve-optimal-force": 5.0,
        },
        "amplified": {
            "f.opensim.ms-activation-exponent": 2.0,
            "f.opensim.ms-reserve-optimal-force": 35.0,
        },
    }.items():
        configured = case.configuration_from_values(values)
        assert configured.activation_exponent == values["f.opensim.ms-activation-exponent"]
        assert configured.reserve_optimal_force_nm == values["f.opensim.ms-reserve-optimal-force"]
        factor_case = case.factor_case(
            case_id,
            {
                key: value
                for key, value in values.items()
                if value
                != {
                    "f.opensim.ms-activation-exponent": 2.0,
                    "f.opensim.ms-reserve-optimal-force": 20.0,
                }[key]
            },
        )
        assert len(factor_case.values) == 2
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values({"f.opensim.ms-activation-exponent": 2.0})
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values(
            {
                "f.opensim.ms-activation-exponent": 2.0,
                "f.opensim.ms-reserve-optimal-force": 20.0,
                "extra": 1.0,
            }
        )
    for exponent in (0.5, 1.0, 1.5, 1.7, 1.74):
        with pytest.raises(pins.OpenSimAuthorityError):
            case.configuration_from_values(
                {
                    "f.opensim.ms-activation-exponent": exponent,
                    "f.opensim.ms-reserve-optimal-force": 20.0,
                }
            )
    assert {domain.factor_id: domain for domain in pins.FACTOR_DOMAINS}[
        "f.opensim.ms-activation-exponent"
    ].lower == 1.75
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values(
            {
                "f.opensim.ms-activation-exponent": 2.0,
                "f.opensim.ms-reserve-optimal-force": 100.0,
            }
        )
    with pytest.raises(pins.OpenSimAuthorityError):
        case.configuration_from_values(
            {
                "f.opensim.ms-activation-exponent": True,
                "f.opensim.ms-reserve-optimal-force": 20.0,
            }
        )
    with pytest.raises(pins.OpenSimAuthorityError):
        case.factor_case("bad", {"unknown": 1.0})


def _mutated(needle: bytes, replacement: bytes, *, count: int = 1) -> bytes:
    raw = contract.model_bytes()
    assert needle in raw
    return raw.replace(needle, replacement, count)


@pytest.mark.parametrize(
    "raw",
    [
        _mutated(b"<mass>8</mass>", b"<mass>9</mass>"),
        _mutated(b'<Thelen2003Muscle name="hip_flexor">', b'<Thelen2003Muscle name="extra">'),
        _mutated(
            b"<max_isometric_force>1200</max_isometric_force>",
            b"<max_isometric_force>1300</max_isometric_force>",
        ),
        _mutated(
            b"<optimal_fiber_length>0.11</optimal_fiber_length>",
            b"<optimal_fiber_length>0.12</optimal_fiber_length>",
        ),
        _mutated(
            b"<tendon_slack_length>0.1024</tendon_slack_length>",
            b"<tendon_slack_length>0.2</tendon_slack_length>",
        ),
        _mutated(b"<location>0.06 1.02 0</location>", b"<location>0.07 1.02 0</location>"),
        _mutated(b"<location>0.06 1.02 0</location>", b"<location>0.06 1.02 0.01</location>"),
        _mutated(b"<optimal_force>20</optimal_force>", b"<optimal_force>25</optimal_force>"),
        _mutated(b"<min_control>-1</min_control>", b"<min_control>-2</min_control>"),
        _mutated(b"<appliesForce>true</appliesForce>", b"<appliesForce>false</appliesForce>"),
        _mutated(
            b"<gravity>0 -9.8066499999999994 0</gravity>",
            b"<gravity>0 -9.81 0</gravity>",
        ),
        _mutated(b'<Model name="planar_leg">', b'<Model name="other">'),
        _mutated(
            b'<Thelen2003Muscle name="hip_flexor">',
            b'<PointActuator name="hip_flexor">',
        ),
        contract.model_bytes() + b"\n<!DOCTYPE x>",
        contract.model_bytes().replace(
            b"</ForceSet>", b'<CoordinateActuator name="extra_reserve" /></ForceSet>', 1
        ),
        b"<not-xml",
        b"",
    ],
)
def test_model_subset_refuses_incompatible_models(raw: bytes) -> None:
    with pytest.raises(model_subset.ModelSubsetError):
        model_subset.validate_model_xml(raw)


def test_analytic_geometry_and_muscle_physiology_oracles() -> None:
    q = (0.0, 0.0, 0.0)
    qd = (0.0, 0.0, 0.0)
    geometry = analytic.muscle_geometry(q, qd)
    hip = geometry["hip_flexor"]
    assert hip.length_m == pytest.approx(math.hypot(0.04 - 0.06, 0.78 - 1.02), rel=1e-12)
    # At rest, moment arms are finite and signed; knee extensor/flexor have opposite signs.
    assert geometry["knee_extensor"].moment_arms_m[1] > 0.0
    assert geometry["knee_flexor"].moment_arms_m[1] < 0.0
    assert geometry["ankle_plantarflexor"].moment_arms_m[2] < 0.0
    assert geometry["ankle_dorsiflexor"].moment_arms_m[2] > 0.0
    point_a = analytic.body_point(q, qd, (0.0, 0.0, 0.0), "ground", (0.0, 1.0, 0.0))[0]
    point_b = analytic.body_point(q, qd, (0.0, 0.0, 0.0), "thigh", (0.0, 0.0, 0.0))[0]
    assert point_a[1] == pytest.approx(1.0)
    assert point_b[1] == pytest.approx(0.9)
    synthetic = fixture.MuscleSpec(
        "synthetic_muscle",
        "ground",
        (0.0, 1.0, 0.0),
        "thigh",
        (0.0, 0.0, 0.0),
        500.0,
        0.1,
        0.0,
    )
    assert analytic.inextensible_tendon_active_force(
        synthetic,
        q,
        qd,
        geometry=analytic.MuscleGeometry(
            name="synthetic_muscle",
            length_m=0.1,
            lengthening_speed_m_s=0.0,
            moment_arms_m=(0.0, 0.0, 0.0),
            origin_m=point_a,
            insertion_m=point_b,
        ),
    ) == pytest.approx(500.0)
    # General invariants across the declared trajectory.
    speeds, accelerations = analytic.differentiate_coordinates(
        fixture.TIMES_S,
        {
            name: tuple(fixture.true_coordinates(t)[name] for t in fixture.TIMES_S)
            for name in fixture.COORDINATE_NAMES
        },
    )
    for index in (0, 50, 100, 150, 200):
        q = tuple(
            fixture.true_coordinates(fixture.TIMES_S[index])[name]
            for name in fixture.COORDINATE_NAMES
        )
        qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
        geom = analytic.muscle_geometry(q, qd)
        columns, fopts = analytic.moment_arm_matrix(q, qd, reserve_optimal_force_nm=20.0)
        assert len(columns) == 3 and all(len(row) == 11 for row in columns)
        assert all(value > 0.0 for value in fopts)
        for muscle in fixture.MUSCLE_SPECS:
            fopt = analytic.inextensible_tendon_active_force(
                muscle, q, qd, geometry=geom[muscle.name]
            )
            assert 0.0 <= fopt <= 2.0 * muscle.max_isometric_force_n
    # Force-velocity inversion invariants.
    assert analytic._fv_inverse(1.0, 1.0, 0.0) == pytest.approx(1.0, abs=1e-6)
    assert analytic._fv_inverse(1.0, 1.0, 0.2) > 1.0
    assert 0.0 < analytic._fv_inverse(1.0, 1.0, -0.2) < 1.0


def test_dynamic_geometry_moment_arms_and_newton_euler_identities() -> None:
    times = fixture.TIMES_S
    speeds, accelerations = analytic.differentiate_coordinates(
        times,
        {
            name: tuple(fixture.true_coordinates(t)[name] for t in times)
            for name in fixture.COORDINATE_NAMES
        },
    )
    index = 50
    time_s = times[index]
    coordinates = fixture.true_coordinates(time_s)
    q = tuple(coordinates[name] for name in fixture.COORDINATE_NAMES)
    qd = tuple(speeds[name][index] for name in fixture.COORDINATE_NAMES)
    qdd = tuple(accelerations[name][index] for name in fixture.COORDINATE_NAMES)
    geometry = analytic.muscle_geometry(q, qd)
    epsilon = 1e-6
    for spec in fixture.MUSCLE_SPECS:
        geom = geometry[spec.name]
        origin = analytic.body_point(q, qd, (0.0, 0.0, 0.0), spec.origin_body, spec.origin_m)[0]
        insertion = analytic.body_point(
            q, qd, (0.0, 0.0, 0.0), spec.insertion_body, spec.insertion_m
        )[0]
        expected_length = math.hypot(insertion[0] - origin[0], insertion[1] - origin[1])
        assert geom.length_m == pytest.approx(expected_length, rel=1e-12)
        for axis in range(3):
            perturbed_plus = list(q)
            perturbed_minus = list(q)
            perturbed_plus[axis] += epsilon
            perturbed_minus[axis] -= epsilon
            plus = analytic.muscle_geometry(tuple(perturbed_plus), qd)[spec.name].length_m
            minus = analytic.muscle_geometry(tuple(perturbed_minus), qd)[spec.name].length_m
            finite_difference = -(plus - minus) / (2.0 * epsilon)
            assert geom.moment_arms_m[axis] == pytest.approx(finite_difference, abs=1e-6)
    load_data = fixture.external_load(time_s)
    load = analytic.ExternalLoadFrame(
        force_x=load_data["force_x"],
        force_y=load_data["force_y"],
        force_z=load_data["force_z"],
        cop_x=load_data["cop_x"],
        cop_y=load_data["cop_y"],
        cop_z=load_data["cop_z"],
        torque_x=load_data["torque_x"],
        torque_y=load_data["torque_y"],
        torque_z=load_data["torque_z"],
    )
    net_moments = analytic.planar_moments(q, qd, qdd, load)
    zero_forces = {name: 0.0 for name in fixture.MUSCLE_NAMES}
    zero_reactions = analytic.joint_reactions(q, qd, qdd, zero_forces, load)
    for joint, component in (
        ("thigh_joint", 0),
        ("shank_joint", 1),
        ("foot_joint", 2),
    ):
        assert zero_reactions[joint].moment_z_nm == pytest.approx(net_moments[component], abs=1e-9)
    muscle_forces = {name: 100.0 for name in fixture.MUSCLE_NAMES}
    reactions = analytic.joint_reactions(q, qd, qdd, muscle_forces, load)
    columns, fopts = analytic.moment_arm_matrix(q, qd, reserve_optimal_force_nm=20.0)
    muscle_generalized = [
        sum(
            columns[axis][muscle_index] * (100.0 / fopts[muscle_index]) for muscle_index in range(8)
        )
        for axis in range(3)
    ]
    for joint, component in (
        ("thigh_joint", 0),
        ("shank_joint", 1),
        ("foot_joint", 2),
    ):
        assert reactions[joint].moment_z_nm == pytest.approx(
            net_moments[component] - muscle_generalized[component], abs=1e-9
        )


def test_recruitment_kkt_and_balance_oracles() -> None:
    columns = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    controls = [0.5, 0.6, 0.7]
    tau = [0.5, 0.6, 0.7]
    assert analytic.moment_balance_residual(controls, columns, tau) == 0.0
    assert analytic.moment_balance_residual(controls, columns, [0.6, 0.6, 0.7]) == pytest.approx(
        0.1
    )
    assert analytic.kkt_residual(controls, columns, [0.0] * 3, [1.0] * 3) == pytest.approx(
        0.0, abs=1e-12
    )
    assert analytic.kkt_residual(
        controls, columns, [0.0] * 3, [1.0] * 3, activation_exponent=1.5
    ) == pytest.approx(0.0, abs=1e-12)
    # An upper-bound control with a positive objective gradient is not KKT optimal.
    at_bound = [1.0, 0.5, 0.2]
    assert analytic.kkt_residual(at_bound, columns, [0.0] * 3, [1.0] * 3) == pytest.approx(2.0)
    with pytest.raises(analytic.OracleError):
        analytic.kkt_residual(controls, columns, [0.0] * 3, [1.0] * 3, activation_exponent=0.5)
    with pytest.raises(analytic.OracleError):
        analytic.moment_balance_residual([0.5], columns, tau)


def test_joint_reaction_oracle_static_and_synthetic_cases() -> None:
    q = (0.0, 0.0, 0.0)
    qd = (0.0, 0.0, 0.0)
    qdd = (0.0, 0.0, 0.0)
    zero_load = analytic.ExternalLoadFrame(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    zero_forces = {name: 0.0 for name in fixture.MUSCLE_NAMES}
    reactions = analytic.joint_reactions(q, qd, qdd, zero_forces, zero_load)
    # Static foot: ankle reaction supports the foot weight (m*g upward) plus the moment
    # required about the ankle by the foot COM offset.
    assert reactions["foot_joint"].force_n == pytest.approx((0.0, 1.0 * fixture.GRAVITY_M_S2))
    assert reactions["foot_joint"].moment_z_nm == pytest.approx(
        -0.05 * (-1.0 * fixture.GRAVITY_M_S2)
    )
    assert reactions["foot_joint"].point_m == pytest.approx((0.0, 0.1))
    assert reactions["shank_joint"].force_n == pytest.approx((0.0, 5.0 * fixture.GRAVITY_M_S2))
    assert reactions["thigh_joint"].force_n == pytest.approx((0.0, 13.0 * fixture.GRAVITY_M_S2))
    with pytest.raises(analytic.OracleError):
        analytic.joint_reactions(q, qd, qdd, {"hip_flexor": 0.0}, zero_load)
    with pytest.raises(analytic.OracleError):
        analytic.joint_reactions(
            q, qd, qdd, {name: float("nan") for name in fixture.MUSCLE_NAMES}, zero_load
        )


def test_fixture_geometry_specs_are_consistent() -> None:
    assert len(fixture.MUSCLE_SPECS) == 8
    assert len(fixture.RESERVE_SPECS) == 3
    metadata = fixture.metadata_object()
    muscles = metadata["musculoskeletal_model"]["muscles"]
    assert [item["name"] for item in muscles] == list(fixture.MUSCLE_NAMES)
    assert muscles[0]["crosses_coordinates"] == ["hip_flexion"]
    assert "hip_flexion" in muscles[6]["crosses_coordinates"]
    assert "knee_flexion" in muscles[6]["crosses_coordinates"]
    assert "knee_flexion" in muscles[7]["crosses_coordinates"]
    assert "ankle_dorsiflexion" in muscles[7]["crosses_coordinates"]
    for item in muscles:
        assert item["path_points"][0]["name"] == "p1"
        assert item["path_points"][1]["name"] == "p2"
        assert item["model_type"] == "Thelen2003Muscle"
    assert fixture.fit_criteria()["moment_balance_residual_max_nm"] == 5e-3
    assert fixture.fit_criteria()["kkt_optimality_residual_max"] == 5e-3
