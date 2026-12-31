import { describe, expect, it } from "vitest";

import { jsonResponse, recordingFetch } from "../test/http-fixtures";
import {
  MUSCULOSKELETAL_RUN_ID,
  musculoskeletalViewRaw,
} from "../test/musculoskeletal-fixtures";
import { FIXTURE_CREDENTIAL, FIXTURE_ORIGIN, readyApiSession } from "../test/session-fixtures";
import { createApiClient } from "./client";
import { ApiClientError } from "./errors";

const WORKSPACE = "ws_opensim-ms-1";
const BASE = `${FIXTURE_ORIGIN}/api/v1/workspaces/${WORKSPACE}`;

describe("the OpenSim musculoskeletal run read", () => {
  it("GETs the encoded run's musculoskeletal view and returns the accepted model", async () => {
    const recorder = recordingFetch(() => jsonResponse(musculoskeletalViewRaw()));
    const client = createApiClient(readyApiSession(), { fetch: recorder.fetch });

    const view = await client.runMusculoskeletal(WORKSPACE, MUSCULOSKELETAL_RUN_ID);

    expect(view.run_id).toBe(MUSCULOSKELETAL_RUN_ID);
    expect(recorder.calls).toHaveLength(1);
    expect(recorder.calls[0]?.url).toBe(
      `${BASE}/runs/${MUSCULOSKELETAL_RUN_ID}/musculoskeletal`,
    );
    expect(recorder.calls[0]?.init.method).toBe("GET");
    expect((recorder.calls[0]?.init.headers as Record<string, string>).Authorization).toBe(
      `Bearer ${FIXTURE_CREDENTIAL}`,
    );
  });

  it("refuses an answer about another run", async () => {
    const recorder = recordingFetch(() =>
      jsonResponse({ ...musculoskeletalViewRaw(), run_id: "run-0000000000-001" }),
    );
    const client = createApiClient(readyApiSession(), { fetch: recorder.fetch });
    await expect(
      client.runMusculoskeletal(WORKSPACE, MUSCULOSKELETAL_RUN_ID),
    ).rejects.toBeInstanceOf(ApiClientError);
  });
});
