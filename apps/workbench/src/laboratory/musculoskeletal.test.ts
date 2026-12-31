import { describe, expect, it } from "vitest";

import { decodeOpenSimMusculoskeletalRunResponse } from "../api/run-decode";
import {
  MUSCULOSKELETAL_RUN_ID,
  musculoskeletalViewRaw,
} from "../test/musculoskeletal-fixtures";
import {
  MUSCULOSKELETAL_JOINTS,
  MUSCULOSKELETAL_MUSCLES,
  alignedForMusculoskeletalComparison,
  differenceOf,
  intervalStats,
  jointStateAt,
  maxAbsDifference,
  muscleStateAt,
} from "./musculoskeletal";

describe("musculoskeletal helper projections", () => {
  it("computes interval statistics and trapezoidal impulse from verified samples", () => {
    const stats = intervalStats([0, 0.01, 0.02, 0.03], [1, 2, 3, 4], 0.01, 0.03);
    expect(stats).not.toBeNull();
    expect(stats?.samples).toBe(3);
    expect(stats?.min).toBe(2);
    expect(stats?.max).toBe(4);
    expect(stats?.mean).toBe(3);
    expect(stats?.peak_to_peak).toBe(2);
    expect(stats?.impulse).toBeCloseTo(0.06, 12);
    expect(intervalStats([0, 0.01], [1, 2], 0.02, 0.03)).toBeNull();
    expect(intervalStats([0, 0.01], [1, 2], 0.01, 0)).toBeNull();
    expect(intervalStats([0, 0.01], [1], 0, 0.01)).toBeNull();
  });

  it("projects estimated muscle and modeled joint quantities without conflation", () => {
    const view = decodeOpenSimMusculoskeletalRunResponse(musculoskeletalViewRaw());
    expect(view).not.toBeNull();
    if (view === null) return;
    const muscle = MUSCULOSKELETAL_MUSCLES[2];
    const knee = MUSCULOSKELETAL_JOINTS[1];
    const state = muscleStateAt(view, muscle.key, 0);
    expect(state.activation).toBeCloseTo(0.26, 6);
    expect(state.forceN).toBeCloseTo(110, 6);
    expect(state.normalizedFiberLength).toBeCloseTo(0.95, 6);
    expect(state.fiberForceN).toBeCloseTo(110, 6);
    expect(state.momentArms.knee_flexion).toBeCloseTo(0.04, 6);
    expect(state.pathP1).toEqual([0.03, 0.98, 0]);
    const joint = jointStateAt(view, knee, 0);
    expect(joint.angleRad).toBeCloseTo(0.698, 6);
    expect(joint.netMomentNm).toBeCloseTo(2.9, 6);
    expect(joint.reactionFxN).toBeCloseTo(-35, 6);
    expect(joint.reactionFyN).toBeCloseTo(-220, 6);
    expect(joint.reactionMomentNm).toBeCloseTo(0.6, 6);
    expect(joint.reserveGeneralizedForceNm).toBeCloseTo(1.4, 6);
  });

  it("compares aligned verified runs and refuses a grid mismatch", () => {
    const left = decodeOpenSimMusculoskeletalRunResponse(musculoskeletalViewRaw());
    const right = decodeOpenSimMusculoskeletalRunResponse(
      musculoskeletalViewRaw(3, "run-2222222222-006", 3),
    );
    const mismatch = decodeOpenSimMusculoskeletalRunResponse(
      musculoskeletalViewRaw(4, "run-3333333333-007", 3),
    );
    expect(left).not.toBeNull();
    expect(right).not.toBeNull();
    expect(mismatch).not.toBeNull();
    if (left === null || right === null || mismatch === null) return;
    expect(alignedForMusculoskeletalComparison(left, right)).toBe(true);
    expect(alignedForMusculoskeletalComparison(left, mismatch)).toBe(false);
    const leftForce = left.channels.find(
      (channel) => channel.quantity_id === "q.opensim.ms-muscle-knee-extensor-force",
    )?.values;
    const rightForce = right.channels.find(
      (channel) => channel.quantity_id === "q.opensim.ms-muscle-knee-extensor-force",
    )?.values;
    expect(differenceOf(leftForce, rightForce)).toEqual([0, 0, 0]);
    expect(maxAbsDifference(leftForce, rightForce)).toBe(0);
    expect(maxAbsDifference([1, 2], [1])).toBeNull();
    expect(left.run_id).toBe(MUSCULOSKELETAL_RUN_ID);
  });
});
