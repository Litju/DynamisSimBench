import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { APPLICATION_INFO } from "../test/api-fixtures";
import { controlledSource } from "../test/controlled-source";
import { stubFetch, unavailableEvents } from "../test/fetch-stub";
import { jsonResponse } from "../test/http-fixtures";
import { laboratoryAnswer } from "../test/laboratory-fixtures";
import { OPEN_SIM_REALIZATION_ID, OPEN_SIM_RUN_ID, openSimEvidenceRaw, openSimViewRaw } from "../test/opensim-fixtures";
import { renderApplication } from "../test/render-app";
import { RUN_LIST, WORKSPACE_ID } from "../test/run-fixtures";
import { readyApiSession } from "../test/session-fixtures";
import { resetLaboratoryStore } from "./store";

afterEach(() => resetLaboratoryStore());

function openSimRunList() {
  const fixture = RUN_LIST as { runs: Record<string, unknown>[] };
  const source = fixture.runs.find((run) => run.status === "verified") ?? fixture.runs[0];
  if (!source) throw new Error("the run fixture must contain an entry");
  const base = structuredClone(source);
  const progress = base.progress as Record<string, unknown> | null | undefined;
  return {
    runs: [
      {
        ...base,
        run_id: OPEN_SIM_RUN_ID,
        status: "verified",
        reasons: [],
        case_id: "nominal",
        realization_id: OPEN_SIM_REALIZATION_ID,
        frame_count: 3,
        duration_s: 0.02,
        timestep_s: 0.01,
        progress: progress ? { ...progress, run_id: OPEN_SIM_RUN_ID } : null,
      },
    ],
  };
}

describe("the OpenSim folio", () => {
  it("reopens a verified run into the shared 3D preview, synchronized plots and fit diagnostics", async () => {
    const recorder = stubFetch(({ url }) => {
      if (url.endsWith(`/runs/${OPEN_SIM_RUN_ID}/opensim`)) return jsonResponse(openSimViewRaw());
      if (url.endsWith(`/runs/${OPEN_SIM_RUN_ID}/evidence`)) return jsonResponse(openSimEvidenceRaw());
      if (url.endsWith("/runs")) return jsonResponse(openSimRunList());
      const laboratory = laboratoryAnswer(url);
      if (laboratory !== null) return laboratory;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    const controlled = controlledSource();
    renderApplication(`/laboratory?workspace=${WORKSPACE_ID}&folio=opensim`, {
      source: controlled.source,
    });
    await waitFor(() => expect(controlled.listening).toBe(true));
    act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));

    expect(
      await screen.findByRole("heading", { name: "OpenSim · model scaling & inverse kinematics" }, { timeout: 10_000 }),
    ).toBeInTheDocument();
    const preview = await screen.findByRole("img", {
      name: "3D preview of the scaled OpenSim planar leg and tracked markers",
    });
    expect(preview.querySelectorAll("[data-marker]")).toHaveLength(8);
    expect(screen.getByRole("img", { name: /Canonical joint angles, rad/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /IK marker residual RMS, m/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /IK marker residual maximum, m/ })).toBeInTheDocument();
    expect(screen.getByText(/thigh: 8\.0 kg · scale 1\.1000\/1\.1000\/1\.1000/)).toBeInTheDocument();
    expect(screen.getAllByText(/peak RMS/).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Download verified report" })).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Scaling measurements" })).toHaveTextContent("thigh_length");
    expect(screen.getByRole("table", { name: "Marker residuals at the current frame" })).toHaveTextContent("1.00e-3");
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${OPEN_SIM_RUN_ID}/opensim`))).toBe(true);
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${OPEN_SIM_RUN_ID}/evidence`))).toBe(true);

    const user = userEvent.setup();
    expect(screen.getByText(/frame 1\/3/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Step +" }));
    expect(screen.getByText(/frame 2\/3/)).toBeInTheDocument();
    const report = within(screen.getByText("Show report text").closest("details") as HTMLElement);
    expect(report.getByText(/OpenSim verified run report/)).toBeInTheDocument();
  });

  it("states when the bound workspace has no verified OpenSim run", async () => {
    stubFetch(({ url }) => {
      if (url.endsWith("/runs")) return jsonResponse({ runs: [] });
      const laboratory = laboratoryAnswer(url);
      if (laboratory !== null) return laboratory;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    const controlled = controlledSource();
    renderApplication(`/laboratory?workspace=${WORKSPACE_ID}&folio=opensim`, {
      source: controlled.source,
    });
    await waitFor(() => expect(controlled.listening).toBe(true));
    act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));
    expect(
      await screen.findByText(/No verified OpenSim run of this workspace yet/, {}, { timeout: 10_000 }),
    ).toBeInTheDocument();
  });
});
