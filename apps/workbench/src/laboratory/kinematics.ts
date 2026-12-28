/**
 * Pure helpers for the OpenSim scaling/inverse-kinematics read model.
 *
 * The OpenSim folio and Study & Runs share these small projections so a run is routed to the
 * OpenSim viewer by its admitted realization identity and channel names stay in one place.
 */

import type { OpenSimChannel, OpenSimRunResponse } from "../api/run-types";

export const OPEN_SIM_REALIZATION_ID = "rl.opensim.planar-leg-scaling-ik";

export const OPEN_SIM_JOINT_CHANNELS = [
  { quantityId: "q.opensim.hip-flexion", label: "Hip flexion" },
  { quantityId: "q.opensim.knee-flexion", label: "Knee flexion" },
  { quantityId: "q.opensim.ankle-dorsiflexion", label: "Ankle dorsiflexion" },
] as const;

export function channelOf(view: OpenSimRunResponse, quantityId: string): OpenSimChannel | undefined {
  return view.channels.find((channel) => channel.quantity_id === quantityId);
}

export function seriesOf(view: OpenSimRunResponse, name: string): readonly number[] | undefined {
  return view.series.find((entry) => entry.name === name)?.values;
}

export function frameIndexAt(time: number, period: number, rows: number): number {
  if (!Number.isFinite(time) || !Number.isFinite(period) || period <= 0 || rows <= 0) {
    return 0;
  }
  return Math.min(rows - 1, Math.max(0, Math.round(time / period)));
}

/** Largest absolute value of an array, or null when empty/non-finite. */
export function maxAbs(values: readonly number[] | undefined): number | null {
  if (values === undefined || values.length === 0) {
    return null;
  }
  let best: number | null = null;
  for (const value of values) {
    if (Number.isFinite(value)) {
      best = best === null ? Math.abs(value) : Math.max(best, Math.abs(value));
    }
  }
  return best;
}
