import { describe, expect, it } from "vitest";

import { jsonResponse, recordingFetch } from "../test/http-fixtures";
import { OPEN_SIM_RUN_ID, openSimViewRaw } from "../test/opensim-fixtures";
import { FIXTURE_CREDENTIAL, FIXTURE_ORIGIN, readyApiSession } from "../test/session-fixtures";
import { createApiClient } from "./client";
import { ApiClientError } from "./errors";

const WORKSPACE = "ws_opensim-1";
const BASE = `${FIXTURE_ORIGIN}/api/v1/workspaces/${WORKSPACE}`;

describe("the OpenSim run read", () => {
  it("GETs the encoded run's OpenSim view and returns the accepted model", async () => {
    const recorder = recordingFetch(() => jsonResponse(openSimViewRaw()));
    const client = createApiClient(readyApiSession(), { fetch: recorder.fetch });

    const view = await client.runOpenSim(WORKSPACE, OPEN_SIM_RUN_ID);

    expect(view.run_id).toBe(OPEN_SIM_RUN_ID);
    expect(recorder.calls).toHaveLength(1);
    expect(recorder.calls[0]?.url).toBe(`${BASE}/runs/${OPEN_SIM_RUN_ID}/opensim`);
    expect(recorder.calls[0]?.init.method).toBe("GET");
    expect((recorder.calls[0]?.init.headers as Record<string, string>).Authorization).toBe(
      `Bearer ${FIXTURE_CREDENTIAL}`,
    );
  });

  it("refuses an answer about another run", async () => {
    const recorder = recordingFetch(() => jsonResponse({ ...openSimViewRaw(), run_id: "run-0000000000-001" }));
    const client = createApiClient(readyApiSession(), { fetch: recorder.fetch });
    await expect(client.runOpenSim(WORKSPACE, OPEN_SIM_RUN_ID)).rejects.toBeInstanceOf(ApiClientError);
  });
});
