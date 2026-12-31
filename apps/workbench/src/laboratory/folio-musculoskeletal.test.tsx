import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { APPLICATION_INFO } from "../test/api-fixtures";
import { controlledSource } from "../test/controlled-source";
import { stubFetch, unavailableEvents } from "../test/fetch-stub";
import { jsonResponse } from "../test/http-fixtures";
import { laboratoryAnswer } from "../test/laboratory-fixtures";
import {
  MUSCULOSKELETAL_REALIZATION_ID,
  MUSCULOSKELETAL_RUN_ID,
  musculoskeletalEvidenceRaw,
  musculoskeletalViewRaw,
} from "../test/musculoskeletal-fixtures";
import { renderApplication } from "../test/render-app";
import { RUN_LIST, WORKSPACE_ID } from "../test/run-fixtures";
import { readyApiSession } from "../test/session-fixtures";
import { resetLaboratoryStore } from "./store";

afterEach(() => resetLaboratoryStore());

const SECOND_RUN_ID = "run-2222222222-006";

function musculoskeletalRunList(runIds = [MUSCULOSKELETAL_RUN_ID]) {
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
        case_id: index === 0 ? "nominal" : "high-activation-exponent",
        realization_id: MUSCULOSKELETAL_REALIZATION_ID,
        frame_count: 3,
        duration_s: 0.02,
        timestep_s: 0.01,
        progress: progress ? { ...progress, run_id: runId } : null,
      };
    }),
  };
}

function serve(url: string, runIds: string[] = [MUSCULOSKELETAL_RUN_ID, SECOND_RUN_ID]) {
  if (url.endsWith(`/runs/${MUSCULOSKELETAL_RUN_ID}/musculoskeletal`)) {
    return jsonResponse(musculoskeletalViewRaw());
  }
  if (url.endsWith(`/runs/${SECOND_RUN_ID}/musculoskeletal`)) {
    return jsonResponse(musculoskeletalViewRaw(3, SECOND_RUN_ID, 3));
  }
  if (url.endsWith(`/runs/${MUSCULOSKELETAL_RUN_ID}/evidence`)) {
    return jsonResponse(musculoskeletalEvidenceRaw());
  }
  if (url.endsWith("/runs")) {
    return jsonResponse(musculoskeletalRunList(runIds));
  }
  const laboratory = laboratoryAnswer(url);
  if (laboratory !== null) return laboratory;
  if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
  return unavailableEvents();
}

async function openFolio(path = `/laboratory?workspace=${WORKSPACE_ID}&folio=musculoskeletal`) {
  const controlled = controlledSource();
  renderApplication(path, { source: controlled.source });
  await waitFor(() => expect(controlled.listening).toBe(true));
  act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));
}

describe("the OpenSim musculoskeletal folio", () => {
  it("reopens a verified run into 3D muscles, plots, inspectors, interval, comparison and exports", async () => {
    const recorder = stubFetch(({ url }) => serve(url));
    await openFolio();

    expect(
      await screen.findByRole(
        "heading",
        {
          name: "Musculoskeletal · estimated muscle forces, activation & modeled joint reactions",
        },
        { timeout: 10_000 },
      ),
    ).toBeInTheDocument();
    const preview = await screen.findByRole("img", {
      name: "3D preview of the OpenSim muscle-actuated planar leg with estimated muscle paths, ground force and modeled joint reactions",
    });
    expect(preview.querySelectorAll("[data-muscle]")).toHaveLength(8);
    expect(preview.querySelectorAll("line[data-joint]")).toHaveLength(3);
    expect(preview.querySelectorAll("[data-marker]")).toHaveLength(8);
    expect(preview.querySelectorAll("[data-cop]")).toHaveLength(1);
    expect(screen.getByRole("img", { name: /Estimated muscle forces, N/ })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Estimated muscle activation, 1/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Modeled Knee joint reaction, N/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /Estimated-force moment balance residual, N·m/ }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/frame 1\/3/).length).toBeGreaterThan(0);
    const muscleInspector = screen.getByRole("table", { name: /Muscle inspector at/ });
    expect(muscleInspector).toHaveTextContent("Knee extensor");
    expect(muscleInspector).toHaveTextContent("Estimated activation");
    expect(muscleInspector).toHaveTextContent("0.2600");
    expect(muscleInspector).toHaveTextContent("110.000");
    const jointInspector = screen.getByRole("table", { name: /Joint inspector at/ });
    expect(jointInspector).toHaveTextContent("Modeled joint reaction force");
    expect(jointInspector).toHaveTextContent("−220.000");
    expect(jointInspector).toHaveTextContent("Net generalized moment (reference)");
    expect(jointInspector).toHaveTextContent("2.9000");
    expect(
      screen.getByText(/Estimated muscle forces and activations are one recruitment-dependent/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("table", { name: "Interval statistics" }),
    ).toHaveTextContent("110.000");
    const forceCompare = await screen.findByRole(
      "table",
      { name: "Muscle force comparison" },
      { timeout: 5_000 },
    );
    expect(forceCompare).toHaveTextContent("Knee extensor");
    const reactionCompare = screen.getByRole("table", { name: "Joint reaction comparison" });
    expect(reactionCompare).toHaveTextContent("Knee joint");
    expect(screen.getByRole("button", { name: "Download verified report (Markdown)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download synchronized view (CSV)" })).toBeInTheDocument();
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${MUSCULOSKELETAL_RUN_ID}/musculoskeletal`))).toBe(true);
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${MUSCULOSKELETAL_RUN_ID}/evidence`))).toBe(true);
    expect(recorder.calls.some((call) => call.url.endsWith(`/runs/${SECOND_RUN_ID}/musculoskeletal`))).toBe(true);

    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Step +" }));
    expect(screen.getAllByText(/frame 2\/3/).length).toBeGreaterThan(0);
    expect(screen.getByRole("table", { name: /Muscle inspector at/ })).toHaveTextContent("117.000");
    expect(screen.getByRole("table", { name: /Joint inspector at/ })).toHaveTextContent("−223.000");
    await user.click(screen.getByRole("button", { name: "Hip flexor" }));
    expect(screen.getByRole("table", { name: /Muscle inspector at/ })).toHaveTextContent("Hip flexor");
    await user.click(screen.getByRole("button", { name: "Ankle joint" }));
    expect(screen.getByRole("table", { name: /Joint inspector at/ })).toHaveTextContent("Ankle joint");
  });

  it("states when the bound workspace has no verified musculoskeletal run", async () => {
    stubFetch(({ url }) => serve(url, []));
    await openFolio();
    expect(
      await screen.findByText(/No verified musculoskeletal run of this workspace yet/, {}, { timeout: 10_000 }),
    ).toBeInTheDocument();
  });

  it("refuses an inverted interval and refuses a comparison grid mismatch", async () => {
    stubFetch(({ url }) => {
      if (url.endsWith(`/runs/${MUSCULOSKELETAL_RUN_ID}/musculoskeletal`)) {
        return jsonResponse(musculoskeletalViewRaw());
      }
      if (url.endsWith(`/runs/${SECOND_RUN_ID}/musculoskeletal`)) {
        return jsonResponse(musculoskeletalViewRaw(4, SECOND_RUN_ID, 3));
      }
      if (url.endsWith(`/runs/${MUSCULOSKELETAL_RUN_ID}/evidence`)) {
        return jsonResponse(musculoskeletalEvidenceRaw());
      }
      if (url.endsWith("/runs")) {
        return jsonResponse(musculoskeletalRunList([MUSCULOSKELETAL_RUN_ID, SECOND_RUN_ID]));
      }
      const laboratory = laboratoryAnswer(url);
      if (laboratory !== null) return laboratory;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    await openFolio();
    expect(
      await screen.findByRole(
        "heading",
        {
          name: "Musculoskeletal · estimated muscle forces, activation & modeled joint reactions",
        },
        { timeout: 10_000 },
      ),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(
        /Comparison refused: the runs are not on one common 100 Hz sample grid/,
        {},
        { timeout: 5_000 },
      ),
    ).toBeInTheDocument();
    const user = userEvent.setup();
    const start = await screen.findByLabelText("Interval start seconds");
    const end = await screen.findByLabelText("Interval end seconds");
    await user.clear(start);
    await user.type(start, "0.02");
    await user.clear(end);
    await user.type(end, "0.01");
    expect(
      await screen.findByText(/Interval refused: the start time must not exceed the end time/),
    ).toBeInTheDocument();
  });
});
