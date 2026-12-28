import { describe, expect, it } from "vitest";

import { INVERSE_DYNAMICS_RUN_ID, inverseDynamicsViewRaw } from "../test/inverse-dynamics-fixtures";
import { decodeOpenSimInverseDynamicsRunResponse } from "./run-decode";

describe("the OpenSim inverse-dynamics read model decoder", () => {
  it("accepts a verified inverse-dynamics view with fifteen canonical channels", () => {
    const decoded = decodeOpenSimInverseDynamicsRunResponse(inverseDynamicsViewRaw());
    expect(decoded).not.toBeNull();
    expect(decoded?.run_id).toBe(INVERSE_DYNAMICS_RUN_ID);
    expect(decoded?.rows).toBe(3);
    expect(decoded?.model.engine_version).toBe("4.6.0");
    expect(decoded?.channels.map((channel) => channel.quantity_id)).toEqual([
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
    ]);
    expect(decoded?.series).toHaveLength(65);
    expect(decoded?.external_loads.applied_cop_offset_x_m).toBe(0);
    expect(decoded?.differentiation.method).toBe("uniform-fourth-order-finite-difference");
    expect(decoded?.summary.moment_residual_max_nm).toBe(1e-14);
  });

  it("accepts a non-zero applied CoP offset and another run id", () => {
    const decoded = decodeOpenSimInverseDynamicsRunResponse(
      inverseDynamicsViewRaw(3, "run-2222222222-006", 0.005),
    );
    expect(decoded?.external_loads.applied_cop_offset_x_m).toBe(0.005);
    expect(decoded?.configuration["f.opensim.id-cop-offset-x"]).toBe(0.005);
  });

  it("refuses a mismatched channel length, status, row count or required channel", () => {
    const wrongLength = inverseDynamicsViewRaw();
    const channels = wrongLength.channels as { values: number[] }[];
    channels[0] = { ...channels[0], values: [0.1] };
    expect(decodeOpenSimInverseDynamicsRunResponse(wrongLength)).toBeNull();
    expect(
      decodeOpenSimInverseDynamicsRunResponse({ ...inverseDynamicsViewRaw(), status: "failed" }),
    ).toBeNull();
    expect(
      decodeOpenSimInverseDynamicsRunResponse({ ...inverseDynamicsViewRaw(), rows: 4 }),
    ).toBeNull();
    const missing = inverseDynamicsViewRaw();
    (missing.channels as unknown[]).pop();
    expect(decodeOpenSimInverseDynamicsRunResponse(missing)).toBeNull();
  });

  it("refuses a model whose digest is not a canonical sha256", () => {
    const raw = inverseDynamicsViewRaw();
    const model = { ...(raw.model as Record<string, unknown>), model_sha256: "not-a-digest" };
    expect(decodeOpenSimInverseDynamicsRunResponse({ ...raw, model })).toBeNull();
  });
});
