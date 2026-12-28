import { describe, expect, it } from "vitest";

import { decodeOpenSimInverseDynamicsRunResponse } from "../api/run-decode";
import {
  INVERSE_DYNAMICS_RUN_ID,
  inverseDynamicsViewRaw,
} from "../test/inverse-dynamics-fixtures";
import {
  INVERSE_DYNAMICS_JOINTS,
  alignedForComparison,
  differenceOf,
  intervalStats,
  jointStateAt,
  maxAbsDifference,
} from "./inverse-dynamics";

describe("inverse-dynamics helper projections", () => {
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

  it("projects canonical signs into the joint inspector state", () => {
    const view = decodeOpenSimInverseDynamicsRunResponse(inverseDynamicsViewRaw());
    expect(view).not.toBeNull();
    if (view === null) return;
    const hip = INVERSE_DYNAMICS_JOINTS[0];
    const knee = INVERSE_DYNAMICS_JOINTS[1];
    const hipState = jointStateAt(view, hip, 0);
    const kneeState = jointStateAt(view, knee, 0);
    expect(hipState.angleRad).toBeCloseTo(0.349, 6);
    expect(hipState.momentNm).toBeCloseTo(6.5, 6);
    expect(hipState.rateRadS).toBeCloseTo(1.64, 6);
    expect(kneeState.angleRad).toBeCloseTo(0.698, 6);
    expect(kneeState.rateRadS).toBeCloseTo(0.3, 6);
    expect(kneeState.accelerationRadS2).toBeCloseTo(2.58, 6);
    expect(kneeState.momentNm).toBeCloseTo(2.9, 6);
    expect(kneeState.residualNm).toBeCloseTo(1e-14, 15);
  });

  it("compares aligned verified runs and refuses a grid mismatch", () => {
    const left = decodeOpenSimInverseDynamicsRunResponse(inverseDynamicsViewRaw());
    const right = decodeOpenSimInverseDynamicsRunResponse(
      inverseDynamicsViewRaw(3, "run-2222222222-006", 0.005),
    );
    const mismatch = decodeOpenSimInverseDynamicsRunResponse(
      inverseDynamicsViewRaw(4, "run-3333333333-007"),
    );
    expect(left).not.toBeNull();
    expect(right).not.toBeNull();
    expect(mismatch).not.toBeNull();
    if (left === null || right === null || mismatch === null) return;
    expect(alignedForComparison(left, right)).toBe(true);
    expect(alignedForComparison(left, mismatch)).toBe(false);
    const leftHip = left.channels.find(
      (channel) => channel.quantity_id === "q.opensim.id-hip-flexion-moment",
    )?.values;
    const rightHip = right.channels.find(
      (channel) => channel.quantity_id === "q.opensim.id-hip-flexion-moment",
    )?.values;
    expect(differenceOf(leftHip, rightHip)).toEqual([0, 0, 0]);
    expect(maxAbsDifference(leftHip, rightHip)).toBe(0);
    expect(maxAbsDifference([1, 2], [1])).toBeNull();
    expect(viewRunId(left)).toBe(INVERSE_DYNAMICS_RUN_ID);
  });
});

function viewRunId(view: { readonly run_id: string }): string {
  return view.run_id;
}
