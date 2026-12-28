import { describe, expect, it } from "vitest";

import { OPEN_SIM_RUN_ID, openSimViewRaw } from "../test/opensim-fixtures";
import { decodeOpenSimRunResponse } from "./run-decode";

describe("the OpenSim run read model decoder", () => {
  it("accepts a verified OpenSim scaling/IK view with five canonical channels", () => {
    const decoded = decodeOpenSimRunResponse(openSimViewRaw());
    expect(decoded).not.toBeNull();
    expect(decoded?.run_id).toBe(OPEN_SIM_RUN_ID);
    expect(decoded?.rows).toBe(3);
    expect(decoded?.model.engine_version).toBe("4.6.0");
    expect(decoded?.channels.map((channel) => channel.quantity_id)).toEqual([
      "q.opensim.hip-flexion",
      "q.opensim.knee-flexion",
      "q.opensim.ankle-dorsiflexion",
      "q.opensim.ik-marker-error-rms",
      "q.opensim.ik-marker-error-max",
    ]);
    expect(decoded?.series).toHaveLength(67);
    expect(decoded?.scaling.scale_factors.thigh).toEqual([1.1, 1.1, 1.1]);
    expect(decoded?.ik.angles_converted_to_radians).toBe(true);
  });

  it("refuses a mismatched channel length or unverified status", () => {
    const wrongLength = openSimViewRaw();
    const channels = wrongLength.channels as { values: number[] }[];
    channels[0] = { ...channels[0], values: [0.1] };
    expect(decodeOpenSimRunResponse(wrongLength)).toBeNull();
    expect(decodeOpenSimRunResponse({ ...openSimViewRaw(), status: "failed" })).toBeNull();
    expect(decodeOpenSimRunResponse({ ...openSimViewRaw(), rows: 4 })).toBeNull();
  });

  it("refuses a model whose digest is not a canonical sha256", () => {
    const raw = openSimViewRaw();
    const model = { ...(raw.model as Record<string, unknown>), model_sha256: "not-a-digest" };
    expect(decodeOpenSimRunResponse({ ...raw, model })).toBeNull();
  });
});
