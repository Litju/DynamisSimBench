import { describe, expect, it } from "vitest";

import {
  MUSCULOSKELETAL_RUN_ID,
  musculoskeletalViewRaw,
} from "../test/musculoskeletal-fixtures";
import { decodeOpenSimMusculoskeletalRunResponse } from "./run-decode";

describe("the OpenSim musculoskeletal read model decoder", () => {
  it("accepts a verified musculoskeletal view with 41 canonical channels and 301 series", () => {
    const decoded = decodeOpenSimMusculoskeletalRunResponse(musculoskeletalViewRaw());
    expect(decoded).not.toBeNull();
    expect(decoded?.run_id).toBe(MUSCULOSKELETAL_RUN_ID);
    expect(decoded?.rows).toBe(3);
    expect(decoded?.model.engine_version).toBe("4.6.0");
    expect(decoded?.channels).toHaveLength(41);
    expect(decoded?.series).toHaveLength(301);
    expect(decoded?.model.muscles).toHaveLength(8);
    expect(decoded?.model.muscles[0]?.path_points).toHaveLength(2);
    expect(decoded?.model.reserves).toHaveLength(3);
    expect(decoded?.recruitment.moment_arm_rank).toBe(3);
    expect(decoded?.recruitment.nullspace_dimension).toBe(5);
    expect(decoded?.recruitment.convergence_criterion).toBe(1e-9);
    expect(decoded?.methods.muscle_force_estimation.method_version).toBe("1.0.0");
    expect(decoded?.summary.moment_balance_residual_max_nm).toBeCloseTo(2.1e-4, 9);
    expect(decoded?.summary.peak_ankle_reaction_force_n).toBe(940);
    expect(decoded?.model.claims.estimated_vs_measured).toContain("none is a measured force");
  });

  it("accepts another recruitment exponent configuration and run id", () => {
    const decoded = decodeOpenSimMusculoskeletalRunResponse(
      musculoskeletalViewRaw(3, "run-2222222222-007", 3),
    );
    expect(decoded?.recruitment.activation_exponent).toBe(3);
    expect(decoded?.configuration["f.opensim.ms-activation-exponent"]).toBe(3);
  });

  it("refuses a mismatched channel length, status, row count or required channel", () => {
    const wrongLength = musculoskeletalViewRaw();
    const channels = wrongLength.channels as { values: number[] }[];
    channels[0] = { ...channels[0], values: [0.1] };
    expect(decodeOpenSimMusculoskeletalRunResponse(wrongLength)).toBeNull();
    expect(
      decodeOpenSimMusculoskeletalRunResponse({ ...musculoskeletalViewRaw(), status: "failed" }),
    ).toBeNull();
    expect(
      decodeOpenSimMusculoskeletalRunResponse({ ...musculoskeletalViewRaw(), rows: 4 }),
    ).toBeNull();
    const missing = musculoskeletalViewRaw();
    (missing.channels as unknown[]).pop();
    expect(decodeOpenSimMusculoskeletalRunResponse(missing)).toBeNull();
    const missingMethod = musculoskeletalViewRaw();
    (missingMethod.methods as Record<string, unknown>).joint_reaction_analysis = null;
    expect(decodeOpenSimMusculoskeletalRunResponse(missingMethod)).toBeNull();
    const badSummary = musculoskeletalViewRaw();
    (badSummary.summary as Record<string, unknown>).kkt_optimality_residual_max = "bad";
    expect(decodeOpenSimMusculoskeletalRunResponse(badSummary)).toBeNull();
  });

  it("refuses truncated series, altered model sets and out-of-range configuration", () => {
    const truncated = musculoskeletalViewRaw();
    (truncated.series as unknown[]).pop();
    expect(decodeOpenSimMusculoskeletalRunResponse(truncated)).toBeNull();
    const renamedMuscle = musculoskeletalViewRaw();
    const muscles = (renamedMuscle.model as { muscles: { name: string }[] }).muscles;
    if (muscles[0] !== undefined) muscles[0].name = "extra_muscle";
    expect(decodeOpenSimMusculoskeletalRunResponse(renamedMuscle)).toBeNull();
    const missingReserve = musculoskeletalViewRaw();
    (missingReserve.model as { reserves: unknown[] }).reserves.pop();
    expect(decodeOpenSimMusculoskeletalRunResponse(missingReserve)).toBeNull();
    const swappedCoordinate = musculoskeletalViewRaw();
    const reserves = (
      swappedCoordinate.model as { reserves: { coordinate: string }[] }
    ).reserves;
    if (reserves[0] !== undefined) reserves[0].coordinate = "knee_flexion";
    expect(decodeOpenSimMusculoskeletalRunResponse(swappedCoordinate)).toBeNull();
    expect(
      decodeOpenSimMusculoskeletalRunResponse(
        musculoskeletalViewRaw(3, MUSCULOSKELETAL_RUN_ID, 1.4),
      ),
    ).toBeNull();
    expect(
      decodeOpenSimMusculoskeletalRunResponse(
        musculoskeletalViewRaw(3, MUSCULOSKELETAL_RUN_ID, 3.5),
      ),
    ).toBeNull();
    const mismatchedConfiguration = musculoskeletalViewRaw();
    (mismatchedConfiguration.configuration as Record<string, number>)[
      "f.opensim.ms-activation-exponent"
    ] = 2.5;
    expect(decodeOpenSimMusculoskeletalRunResponse(mismatchedConfiguration)).toBeNull();
  });

  it("refuses a model whose digest is not a canonical sha256 or whose muscles are missing", () => {
    const raw = musculoskeletalViewRaw();
    const model = { ...(raw.model as Record<string, unknown>), model_sha256: "not-a-digest" };
    expect(decodeOpenSimMusculoskeletalRunResponse({ ...raw, model })).toBeNull();
    const badMuscles = {
      ...(raw.model as Record<string, unknown>),
      muscles: (raw.model as { muscles: unknown[] }).muscles.slice(0, 7),
    };
    expect(
      decodeOpenSimMusculoskeletalRunResponse({ ...raw, model: badMuscles }),
    ).toBeNull();
  });
});
