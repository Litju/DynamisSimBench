/**
 * Pure helpers for the OpenSim inverse-dynamics read model.
 *
 * The inverse-dynamics folio and Study & Runs share these projections so a run is routed by
 * its admitted realization identity, joint channel names stay in one place, and interval and
 * comparison calculations are deterministic functions over the verified view only.
 */

import type { OpenSimChannel, OpenSimInverseDynamicsRunResponse } from "../api/run-types";

export const OPEN_SIM_INVERSE_DYNAMICS_REALIZATION_ID = "rl.opensim.planar-leg-inverse-dynamics";

export const INVERSE_DYNAMICS_JOINTS = [
  {
    key: "hip_flexion",
    label: "Hip flexion",
    short: "Hip",
    angleQuantityId: "q.opensim.hip-flexion",
    momentQuantityId: "q.opensim.id-hip-flexion-moment",
    powerQuantityId: "q.opensim.id-hip-flexion-power",
    rateSign: 1,
  },
  {
    key: "knee_flexion",
    label: "Knee flexion",
    short: "Knee",
    angleQuantityId: "q.opensim.knee-flexion",
    momentQuantityId: "q.opensim.id-knee-flexion-moment",
    powerQuantityId: "q.opensim.id-knee-flexion-power",
    rateSign: -1,
  },
  {
    key: "ankle_dorsiflexion",
    label: "Ankle dorsiflexion",
    short: "Ankle",
    angleQuantityId: "q.opensim.ankle-dorsiflexion",
    momentQuantityId: "q.opensim.id-ankle-dorsiflexion-moment",
    powerQuantityId: "q.opensim.id-ankle-dorsiflexion-power",
    rateSign: 1,
  },
] as const;

export type InverseDynamicsJoint = (typeof INVERSE_DYNAMICS_JOINTS)[number];
export type InverseDynamicsJointKey = InverseDynamicsJoint["key"];

export function channelOfInverseDynamics(
  view: OpenSimInverseDynamicsRunResponse,
  quantityId: string,
): OpenSimChannel | undefined {
  return view.channels.find((channel) => channel.quantity_id === quantityId);
}

export function seriesOfInverseDynamics(
  view: OpenSimInverseDynamicsRunResponse,
  name: string,
): readonly number[] | undefined {
  return view.series.find((entry) => entry.name === name)?.values;
}

export interface JointState {
  readonly angleRad: number | null;
  readonly rateRadS: number | null;
  readonly accelerationRadS2: number | null;
  readonly momentNm: number | null;
  readonly powerW: number | null;
  readonly residualNm: number | null;
}

function valueAt(values: readonly number[] | undefined, frame: number): number | null {
  if (values === undefined || frame < 0 || frame >= values.length) {
    return null;
  }
  const value = values[frame];
  return value !== undefined && Number.isFinite(value) ? value : null;
}

export function jointStateAt(
  view: OpenSimInverseDynamicsRunResponse,
  joint: InverseDynamicsJoint,
  frame: number,
): JointState {
  const angle = valueAt(channelOfInverseDynamics(view, joint.angleQuantityId)?.values, frame);
  const moment = valueAt(channelOfInverseDynamics(view, joint.momentQuantityId)?.values, frame);
  const power = valueAt(channelOfInverseDynamics(view, joint.powerQuantityId)?.values, frame);
  const rawRate = valueAt(seriesOfInverseDynamics(view, `coordinate.${joint.key}.speed`), frame);
  const rawAcceleration = valueAt(
    seriesOfInverseDynamics(view, `coordinate.${joint.key}.acceleration`),
    frame,
  );
  return {
    angleRad: angle,
    rateRadS: rawRate === null ? null : rawRate * joint.rateSign,
    accelerationRadS2: rawAcceleration === null ? null : rawAcceleration * joint.rateSign,
    momentNm: moment,
    powerW: power,
    residualNm: valueAt(seriesOfInverseDynamics(view, `joint.${joint.key}.moment_residual`), frame),
  };
}

export interface IntervalStats {
  readonly start_s: number;
  readonly end_s: number;
  readonly samples: number;
  readonly min: number;
  readonly max: number;
  readonly mean: number;
  readonly peak_to_peak: number;
  readonly impulse: number;
}

export function intervalStats(
  t: readonly number[],
  values: readonly number[],
  startS: number,
  endS: number,
): IntervalStats | null {
  if (
    t.length === 0 ||
    t.length !== values.length ||
    !Number.isFinite(startS) ||
    !Number.isFinite(endS) ||
    startS > endS
  ) {
    return null;
  }
  const selectedT: number[] = [];
  const selected: number[] = [];
  for (let index = 0; index < t.length; index += 1) {
    const time = t[index];
    const value = values[index];
    if (
      time === undefined ||
      value === undefined ||
      !Number.isFinite(time) ||
      !Number.isFinite(value)
    ) {
      return null;
    }
    if (time >= startS - 1e-12 && time <= endS + 1e-12) {
      selectedT.push(time);
      selected.push(value);
    }
  }
  if (selected.length === 0) {
    return null;
  }
  let min = selected[0] as number;
  let max = min;
  let sum = 0;
  for (const value of selected) {
    min = Math.min(min, value);
    max = Math.max(max, value);
    sum += value;
  }
  let impulse = 0;
  for (let index = 1; index < selected.length; index += 1) {
    const previousT = selectedT[index - 1] as number;
    const currentT = selectedT[index] as number;
    const previous = selected[index - 1] as number;
    const current = selected[index] as number;
    impulse += 0.5 * (previous + current) * (currentT - previousT);
  }
  return {
    start_s: selectedT[0] as number,
    end_s: selectedT[selectedT.length - 1] as number,
    samples: selected.length,
    min,
    max,
    mean: sum / selected.length,
    peak_to_peak: max - min,
    impulse,
  };
}

export function alignedForComparison(
  left: OpenSimInverseDynamicsRunResponse,
  right: OpenSimInverseDynamicsRunResponse,
): boolean {
  return (
    left.rows === right.rows &&
    Math.abs(left.sample_period_s - right.sample_period_s) <= 1e-12 &&
    Math.abs(left.duration_s - right.duration_s) <= 1e-9
  );
}

export function differenceOf(
  left: readonly number[] | undefined,
  right: readonly number[] | undefined,
): number[] | null {
  if (left === undefined || right === undefined || left.length !== right.length) {
    return null;
  }
  const result: number[] = [];
  for (let index = 0; index < left.length; index += 1) {
    const a = left[index];
    const b = right[index];
    if (a === undefined || b === undefined || !Number.isFinite(a) || !Number.isFinite(b)) {
      return null;
    }
    result.push(a - b);
  }
  return result;
}

export function maxAbsDifference(
  left: readonly number[] | undefined,
  right: readonly number[] | undefined,
): number | null {
  const differences = differenceOf(left, right);
  if (differences === null || differences.length === 0) {
    return null;
  }
  return differences.reduce((best, value) => Math.max(best, Math.abs(value)), 0);
}
