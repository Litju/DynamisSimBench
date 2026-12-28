import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { APPLICATION_INFO } from "../test/api-fixtures";
import { controlledSource } from "../test/controlled-source";
import { stubFetch, unavailableEvents } from "../test/fetch-stub";
import { jsonResponse } from "../test/http-fixtures";
import {
  INVERSE_DYNAMICS_REALIZATION_ID,
  INVERSE_DYNAMICS_RUN_ID,
  inverseDynamicsEvidenceRaw,
  inverseDynamicsViewRaw,
} from "../test/inverse-dynamics-fixtures";
import { laboratoryAnswer } from "../test/laboratory-fixtures";
import { renderApplication } from "../test/render-app";
import { RUN_LIST, WORKSPACE_ID } from "../test/run-fixtures";
import { readyApiSession } from "../test/session-fixtures";
import { resetLaboratoryStore } from "./store";

afterEach(() => resetLaboratoryStore());

const SECOND_RUN_ID = "run-2222222222-006";

function inverseDynamicsRunList(runIds = [INVERSE_DYNAMICS_RUN_ID]) {
  const fixture = RUN_LIST as { runs: Record<string, unknown>[] };
  const source = fixture.runs.find((run) => run.status === "verified") ?? fixture.runs[0];
  if (!source) throw new Error("the run fixture must contain an entry");
  return {
    runs: runIds.map((runId, index) => {
      const base = structuredClone(source);
      const progress = base.progress as Record<string, unknown> | null | undefined;
      return {
        ...base,
        run_id: runId,
        status: "verified",
        reasons: [],
        case_id: index === 0 ? "nominal" : "anterior-cop-offset",
        realization_id: INVERSE_DYNAMICS_REALIZATION_ID,
        frame_count: 3,
        duration_s: 0.02,
        timestep_s: 0.01,
        progress: progress ? { ...progress, run_id: runId } : null,
      };
    }),
  };
}

describe("the OpenSim inverse-dynamics folio", () => {
  it("reopens a verified run into 3D, plots, joint inspector, interval, comparison and exports", async () => {
    const recorder = stubFetch(({ url }) => {
      if (url.endsWith(`/runs/${INVERSE_DYNAMICS_RUN_ID}/inverse-dynamics`)) {
        return jsonResponse(inverseDynamicsViewRaw());
      }
      if (url.endsWith(`/runs/${SECOND_RUN_ID}/inverse-dynamics`)) {
        return jsonResponse(inverseDynamicsViewRaw(3, SECOND_RUN_ID, 0.005));
      }
      if (url.endsWith(`/runs/${INVERSE_DYNAMICS_RUN_ID}/evidence`)) {
        return jsonResponse(inverseDynamicsEvidenceRaw());
      }
      if (url.endsWith("/runs")) {
        return jsonResponse(inverseDynamicsRunList([INVERSE_DYNAMICS_RUN_ID, SECOND_RUN_ID]));
      }
      const laboratory = laboratoryAnswer(url);
      if (laboratory !== null) return laboratory;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    const controlled = controlledSource();
    renderApplication(`/laboratory?workspace=${WORKSPACE_ID}&folio=inverse-dynamics`, {
      source: controlled.source,
    });
    await waitFor(() => expect(controlled.listening).toBe(true));
    act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));

    expect(
      await screen.findByRole(
        "heading",
        { name: "Inverse dynamics · measured-motion net joint moments" },
        { timeout: 10_000 },
      ),
    ).toBeInTheDocument();
    const preview = await screen.findByRole("img", {
      name: "3D preview of the OpenSim inverse-dynamics planar leg, external force and net joint moments",
    });
    expect(preview.querySelectorAll("[data-marker]")).toHaveLength(8);
    expect(preview.querySelectorAll("[data-cop]")).toHaveLength(1);
    expect(
      screen.getByRole("img", { name: /Canonical joint angles, rad/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Canonical net generalized moments, N·m/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Ground-reaction force, N/ }),
    ).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Total kinetic energy, J/ })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /OpenSim–analytical moment residual, N·m/ }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/frame 1\/3/).length).toBeGreaterThan(0);
    expect(
      screen.getByRole("table", { name: /Joint inspector at/ }),
    ).toHaveTextContent("Net generalized moment");
    expect(
      screen.getByRole("table", { name: /Joint inspector at/ }),
    ).toHaveTextContent("6.5000");
    expect(
      screen.getByRole("table", { name: "Interval moment statistics" }),
    ).toHaveTextContent("0.122");
    const comparison = await screen.findByRole(
      "table",
      { name: "Comparison model and moments" },
      { timeout: 5_000 },
    );
    expect(comparison).toHaveTextContent(SECOND_RUN_ID);
    expect(screen.getByText(/OpenSim inverse-dynamics verified run report/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download verified report" })).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Download synchronized CSV" }),
    ).toBeInTheDocument();
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${INVERSE_DYNAMICS_RUN_ID}/inverse-dynamics`))).toBe(
      true,
    );
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${INVERSE_DYNAMICS_RUN_ID}/evidence`))).toBe(true);
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${SECOND_RUN_ID}/inverse-dynamics`))).toBe(
      true,
    );

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Step +" }));
    expect(screen.getAllByText(/frame 2\/3/).length).toBeGreaterThan(0);
    expect(
      screen.getByRole("table", { name: /Joint inspector at/ }),
    ).toHaveTextContent("6.1000");
    await user.click(screen.getByRole("button", { name: "Knee flexion" }));
    const inspector = screen.getByRole("table", { name: /Joint inspector at/ });
    expect(inspector).toHaveTextContent("Knee flexion");
    expect(inspector).toHaveTextContent("3.1000");
    expect(inspector).toHaveTextContent("0.3200");
  });

  it("states when the bound workspace has no verified inverse-dynamics run", async () => {
    stubFetch(({ url }) => {
      if (url.endsWith("/runs")) return jsonResponse({ runs: [] });
      const laboratory = laboratoryAnswer(url);
      if (laboratory !== null) return laboratory;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    const controlled = controlledSource();
    renderApplication(`/laboratory?workspace=${WORKSPACE_ID}&folio=inverse-dynamics`, {
      source: controlled.source,
    });
    await waitFor(() => expect(controlled.listening).toBe(true));
    act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));
    expect(
      await screen.findByText(/No verified inverse-dynamics run of this workspace yet/, {}, { timeout: 10_000 }),
    ).toBeInTheDocument();
  });

  it("shows a refusal when the interval is inverted", async () => {
    stubFetch(({ url }) => {
      if (url.endsWith(`/runs/${INVERSE_DYNAMICS_RUN_ID}/inverse-dynamics`)) {
        return jsonResponse(inverseDynamicsViewRaw());
      }
      if (url.endsWith(`/runs/${INVERSE_DYNAMICS_RUN_ID}/evidence`)) {
        return jsonResponse(inverseDynamicsEvidenceRaw());
      }
      if (url.endsWith("/runs")) return jsonResponse(inverseDynamicsRunList());
      const laboratory = laboratoryAnswer(url);
      if (laboratory !== null) return laboratory;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    const controlled = controlledSource();
    renderApplication(`/laboratory?workspace=${WORKSPACE_ID}&folio=inverse-dynamics`, {
      source: controlled.source,
    });
    await waitFor(() => expect(controlled.listening).toBe(true));
    act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));
    await screen.findByRole("heading", { name: "Inverse dynamics · measured-motion net joint moments" }, { timeout: 10_000 });
    const user = userEvent.setup();
    const start = await screen.findByLabelText("Interval start (s)");
    const end = await screen.findByLabelText("Interval end (s)");
    await user.clear(start);
    await user.type(start, "0.02");
    await user.clear(end);
    await user.type(end, "0.01");
    expect(await screen.findByText(/The interval start must precede its end/)).toBeInTheDocument();
  });
});
