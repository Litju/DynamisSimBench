import { describe, expect, it } from "vitest";

import { jsonResponse, recordingFetch } from "../test/http-fixtures";
import { INVERSE_DYNAMICS_RUN_ID, inverseDynamicsViewRaw } from "../test/inverse-dynamics-fixtures";
import { FIXTURE_CREDENTIAL, FIXTURE_ORIGIN, readyApiSession } from "../test/session-fixtures";
import { createApiClient } from "./client";
import { ApiClientError } from "./errors";

const WORKSPACE = "ws_opensim-id-1";
const BASE = `${FIXTURE_ORIGIN}/api/v1/workspaces/${WORKSPACE}`;

describe("the OpenSim inverse-dynamics run read", () => {
  it("GETs the encoded run's inverse-dynamics view and returns the accepted model", async () => {
    const recorder = recordingFetch(() => jsonResponse(inverseDynamicsViewRaw()));
    const client = createApiClient(readyApiSession(), { fetch: recorder.fetch });

    const view = await client.runInverseDynamics(WORKSPACE, INVERSE_DYNAMICS_RUN_ID);

    expect(view.run_id).toBe(INVERSE_DYNAMICS_RUN_ID);
    expect(recorder.calls).toHaveLength(1);
    expect(recorder.calls[0]?.url).toBe(
      `${BASE}/runs/${INVERSE_DYNAMICS_RUN_ID}/inverse-dynamics`,
    );
    expect(recorder.calls[0]?.init.method).toBe("GET");
    expect((recorder.calls[0]?.init.headers as Record<string, string>).Authorization).toBe(
      `Bearer ${FIXTURE_CREDENTIAL}`,
    );
  });

  it("refuses an answer about another run", async () => {
    const recorder = recordingFetch(() =>
      jsonResponse({ ...inverseDynamicsViewRaw(), run_id: "run-0000000000-001" }),
    );
    const client = createApiClient(readyApiSession(), { fetch: recorder.fetch });
    await expect(client.runInverseDynamics(WORKSPACE, INVERSE_DYNAMICS_RUN_ID)).rejects.toBeInstanceOf(
      ApiClientError,
    );
  });
});
