import { describe, expect, it } from "vitest";

import { decodeRunListResponse } from "../api/run-decode";
import { RUN_LIST } from "../test/run-fixtures";
import { OPEN_SIM_REALIZATION_ID } from "./kinematics";
import { buildCatalogue } from "./sources";

describe("the laboratory recording catalogue", () => {
  it("keeps OpenSim runs out of the squat replay list while retaining MuJoCo runs", () => {
    const decoded = decodeRunListResponse(RUN_LIST);
    const verified = decoded?.runs.find((run) => run.status === "verified");
    expect(verified).toBeDefined();
    if (!verified) return;
    expect(buildCatalogue(undefined, { runs: [verified] })).toHaveLength(1);
    expect(
      buildCatalogue(undefined, {
        runs: [{ ...verified, realization_id: OPEN_SIM_REALIZATION_ID }],
      }),
    ).toHaveLength(0);
  });
});
