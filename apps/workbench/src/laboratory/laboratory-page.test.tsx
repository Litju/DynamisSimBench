/**
 * The laboratory route, rendered the way the application renders it: the production route
 * tree, session provider, typed client and Query cache, over a stubbed network that answers
 * with the real published read models and catalogued Arrow frames.
 *
 * jsdom has no WebGL, so the stage reports itself unavailable and every other pane must still
 * work — which is the degraded state a host without WebGL2 would see.
 */

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";

import { APPLICATION_INFO } from "../test/api-fixtures";
import { controlledSource } from "../test/controlled-source";
import { stubFetch, unavailableEvents } from "../test/fetch-stub";
import { jsonResponse } from "../test/http-fixtures";
import { laboratoryAnswer } from "../test/laboratory-fixtures";
import { renderApplication } from "../test/render-app";
import { NOMINAL_RUN_ID, scriptedRunService, WORKSPACE_ID } from "../test/run-fixtures";
import { FIXTURE_CREDENTIAL, readyApiSession } from "../test/session-fixtures";
import { useUiStore } from "../store/ui";
import { resetLaboratoryStore, useLaboratoryStore } from "./store";

afterEach(() => {
  resetLaboratoryStore();
  useUiStore.setState({ theme: "dark" });
});

async function renderLaboratory(
  workspaceId?: string,
  address?: string,
  runService?: ReturnType<typeof scriptedRunService>,
) {
  const recorder = stubFetch(({ url, init }) => {
    const runAnswer = runService?.answer(url, init) ?? null;
    if (runAnswer !== null) return runAnswer;
    const answer = laboratoryAnswer(url);
    if (answer !== null) return answer;
    if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
    return unavailableEvents();
  });
  const controlled = controlledSource();
  const location =
    address ?? (workspaceId === undefined ? "/laboratory" : `/laboratory?workspace=${workspaceId}`);
  const view = renderApplication(location, { source: controlled.source });
  await waitFor(() => expect(controlled.listening).toBe(true));
  act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));
  await screen.findByRole("heading", { name: "Biomechanics Laboratory" }, { timeout: 10_000 });
  // The stage is drawn on the Laboratory folio, where the laboratory opens unless asked.
  if (address === undefined) await screen.findByTestId("stage-hud", {}, { timeout: 10_000 });
  return { ...view, calls: recorder.calls };
}

describe("the laboratory route", () => {
  it("says what it needs in a runtime with no ready session", async () => {
    renderApplication("/laboratory");

    expect(
      await screen.findByText(
        /A ready local API session is required to read the laboratory dataset/,
        {},
        // The first render loads the route's lazy chunk.
        { timeout: 10_000 },
      ),
    ).toBeInTheDocument();
  });

  it("waits for a desktop session that is still starting, and reports one that failed or stopped", async () => {
    const recorder = stubFetch(() => unavailableEvents());
    const controlled = controlledSource();
    renderApplication("/laboratory", { source: controlled.source });
    await waitFor(() => expect(controlled.listening).toBe(true));

    act(() => controlled.publish({ phase: "starting" }));
    const waiting = await screen.findByText(/Waiting for the local API session/, {}, { timeout: 10_000 });
    expect(waiting.closest("section")).toHaveAttribute("data-session-phase", "starting");
    expect(waiting.closest("section")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByText(/ordinary browser/)).toBeNull();

    act(() => controlled.publish({ phase: "failed", failure: "unexpected_exit", restartRequired: true }));
    const failed = await screen.findByRole("alert");
    expect(failed.closest("section")).toHaveAttribute("data-session-phase", "failed");
    expect(failed).toHaveTextContent(/read once the session is ready again/);

    act(() => controlled.publish({ phase: "stopped" }));
    await waitFor(() => expect(document.querySelector("[data-session-phase]")).toHaveAttribute("data-session-phase", "stopped"));
    expect(screen.getByRole("alert")).toBeInTheDocument();

    act(() => controlled.publish({ phase: "incompatible", apiVersion: "v2", protocolVersion: 3 }));
    await waitFor(() => expect(document.querySelector("[data-session-phase]")).toHaveAttribute("data-session-phase", "incompatible"));
    // No laboratory read was attempted without a ready session.
    expect(recorder.calls.some((call) => call.url.includes("/laboratory"))).toBe(false);
  });

  it("reads the dataset over the typed client and states its provenance", async () => {
    const { calls } = await renderLaboratory();
    const laboratory = calls.filter((call) => call.url.includes("/laboratory"));

    expect(laboratory.map((call) => new URL(call.url).pathname).sort()).toEqual([
      "/api/v1/laboratory",
      "/api/v1/laboratory/model",
      "/api/v1/laboratory/recordings/repetition",
      "/api/v1/laboratory/recordings/repetition/frames/kinematics",
      "/api/v1/laboratory/recordings/repetition/frames/kinetics",
      "/api/v1/laboratory/recordings/repetition/frames/pose",
    ]);
    for (const call of laboratory) {
      expect(call.init.method).toBe("GET");
      expect((call.init.headers as Record<string, string>).Authorization).toBe(`Bearer ${FIXTURE_CREDENTIAL}`);
    }
    const provenance = screen.getByLabelText("Provenance");
    expect(provenance).toHaveTextContent("d3b4edafc090");
    expect(provenance).toHaveTextContent("c91b2fa2ca1e");
    expect(provenance).toHaveTextContent(/not sealed DynamisSimBench evidence/i);
    expect(document.body).not.toHaveTextContent(FIXTURE_CREDENTIAL);
  });

  it("reads the workspace study catalogue and enables preflight for its nominal configuration", async () => {
    const service = scriptedRunService();
    await renderLaboratory(WORKSPACE_ID, undefined, service);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Study & Runs/ }));

    expect(await screen.findByRole("heading", { name: "Study & model" })).toBeInTheDocument();
    expect(screen.getByLabelText("Study")).toHaveValue("st.squat.configuration");
    expect(screen.getByRole("button", { name: "Preflight" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Execute run" })).toBeDisabled();
    expect(service.state.requests.some((request) => request.path === "/studies")).toBe(true);
  });

  it("keeps every pane working when the runtime has no WebGL", async () => {
    await renderLaboratory();

    expect(screen.getByText("Stage unavailable")).toBeInTheDocument();
    expect(screen.getByTestId("stage-hud")).toHaveTextContent("t 0.000 s");
    expect(screen.getByRole("slider", { name: "Playback position" })).toHaveAttribute("aria-valuemax", "5.5");
    expect(screen.getAllByRole("img", { name: /Click to seek/ })).toHaveLength(3);
    expect(within(screen.getByLabelText("Inspector")).getByText("Knee · left")).toBeInTheDocument();
    await userEvent.setup().click(screen.getByRole("button", { name: "Recordings & model" }));
    expect(screen.getByRole("button", { name: /Back squat — nominal/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("moves one clock from the keyboard and the track", async () => {
    const user = userEvent.setup();
    await renderLaboratory();

    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(screen.getByTestId("playback-frame")).toHaveTextContent("3");
    expect(screen.getByTestId("stage-hud")).toHaveTextContent("t 0.020 s");

    await user.keyboard("{Shift>}{ArrowRight}{/Shift}");
    expect(screen.getByTestId("playback-frame")).toHaveTextContent("13");

    const track = screen.getByRole("slider", { name: "Playback position" });
    track.focus();
    await user.keyboard("{End}");
    expect(screen.getByTestId("playback-frame")).toHaveTextContent("551");
    await user.keyboard("{Home}");
    expect(screen.getByTestId("playback-time")).toHaveTextContent("0.000");

    await user.click(document.body);
    await user.keyboard("]");
    expect(useLaboratoryStore.getState().time).toBeCloseTo(1.0, 6);
    expect(screen.getByTestId("stage-hud")).toHaveTextContent(/descent/i);
  });

  it("opens the exact signal behind an analysis preview without losing the clock", async () => {
    const user = userEvent.setup();
    await renderLaboratory();
    await user.click(screen.getByRole("button", { name: "Next frame" }));
    await user.click(screen.getByRole("button", { name: /Analysis/ }));
    await user.click(screen.getByRole("button", { name: "CoP margin (mm)" }));
    expect(screen.getByRole("button", { name: "Balance" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByTestId("playback-frame")).toHaveTextContent("2");
    expect(screen.getByRole("img", { name: /Balance — margins/ })).toBeInTheDocument();
  });

  it("plays and pauses", async () => {
    const user = userEvent.setup();
    await renderLaboratory();

    await user.click(screen.getByRole("button", { name: "Play" }));
    expect(screen.getByRole("button", { name: "Pause" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(useLaboratoryStore.getState().frame).toBeGreaterThan(0), { timeout: 5_000 });
    await user.click(screen.getByRole("button", { name: "Pause" }));
    expect(useLaboratoryStore.getState().playing).toBe(false);
  });

  it("selects one joint everywhere from the model tree", async () => {
    const user = userEvent.setup();
    await renderLaboratory();

    await user.click(screen.getByRole("button", { name: "Recordings & model" }));
    await user.click(screen.getByRole("button", { name: /Thigh L/ }));

    const inspector = screen.getByLabelText("Inspector");
    expect(within(inspector).getByText("Hip · left")).toBeInTheDocument();
    expect(within(inspector).getByText(/hip_flexion_l · hinge about −y · thigh_l/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "hip_adduction_l" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "hip_adduction_l" }));
    expect(within(inspector).getByText("Hip adduction · left")).toBeInTheDocument();
    expect(useLaboratoryStore.getState().selectedJoint).toBe("hip_adduction_l");
  });

  it("turns the folios: Model Atlas, Analysis and Evidence", async () => {
    const user = userEvent.setup();
    await renderLaboratory();
    const folios = screen.getByRole("navigation", { name: "Folios" });

    await user.click(within(folios).getByRole("button", { name: /Model Atlas/ }));
    expect(screen.getByRole("heading", { name: "The athlete and the bar, in the standing keyframe" })).toBeInTheDocument();
    expect(screen.getByText(/Total 95.0000 kg/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Select Thigh" }));
    expect(useLaboratoryStore.getState().selectedBody).toBe("thigh_l");

    await user.click(within(folios).getByRole("button", { name: /Analysis/ }));
    expect(screen.getByRole("heading", { name: "Ledger of work and energy" })).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: "Summa" })).toBeInTheDocument();
    expect(screen.getByText(/Work–energy ledger residual: .* — balances/)).toBeInTheDocument();

    await user.click(within(folios).getByRole("button", { name: /Evidence/ }));
    expect(screen.getByTestId("check-tally")).toHaveTextContent("22 pass · 0 fail");
    expect(screen.getByRole("table", { name: "Contact checks" })).toBeInTheDocument();
    expect(
      screen.getByText(/The MuJoCo worker that generated them is not run by this read-only integration\./),
    ).toBeInTheDocument();
  });

  it("opens on the folio its address names, then drops the request and keeps the workspace", async () => {
    const { router } = await renderLaboratory(undefined, "/laboratory?workspace=ws_1&folio=analysis");

    const folios = screen.getByRole("navigation", { name: "Folios" });
    expect(within(folios).getByRole("button", { pressed: true })).toHaveTextContent("Analysis");
    await waitFor(() => expect(router.state.location.search).toEqual({ workspace: "ws_1" }));
    expect(useLaboratoryStore.getState().folio).toBe("analysis");
  });

  it("ignores a folio it does not have", async () => {
    const { router } = await renderLaboratory(undefined, "/laboratory?folio=nowhere");

    const folios = screen.getByRole("navigation", { name: "Folios" });
    expect(within(folios).getByRole("button", { pressed: true })).toHaveTextContent("Laboratory");
    expect(useLaboratoryStore.getState().folio).toBe("laboratory");
    await waitFor(() => expect(router.state.location.search).toEqual({}));
  });

  it("keeps its workspace binding across a new session generation", async () => {
    const recorder = stubFetch(({ url }) => {
      const answer = laboratoryAnswer(url);
      if (answer !== null) return answer;
      if (url.endsWith("/info")) return jsonResponse(APPLICATION_INFO);
      return unavailableEvents();
    });
    const controlled = controlledSource();
    renderApplication("/laboratory?workspace=ws_1", { source: controlled.source });
    await waitFor(() => expect(controlled.listening).toBe(true));
    act(() => controlled.publish({ phase: "ready", api: readyApiSession() }));
    await screen.findByRole("heading", { name: "Biomechanics Laboratory" }, { timeout: 10_000 });
    expect(useLaboratoryStore.getState().workspaceId).toBe("ws_1");

    act(() => controlled.publish({ phase: "ready", api: readyApiSession({ credential: "second-generation-credential" }) }));
    await waitFor(() => expect(useLaboratoryStore.getState().workspaceId).toBe("ws_1"));
    expect(recorder.calls.length).toBeGreaterThan(0);
  });

  it("shows what the checks reject in an ablation", async () => {
    const user = userEvent.setup();
    await renderLaboratory();

    await user.selectOptions(screen.getByRole("combobox", { name: "Stage recording" }), "dataset:ablation-no-internal-model");
    await waitFor(() => expect(screen.getByLabelText("Provenance")).toHaveTextContent("6d34a139189a"), { timeout: 10_000 });
    await user.click(within(screen.getByRole("navigation", { name: "Folios" })).getByRole("button", { name: /Evidence/ }));

    expect(screen.getByTestId("check-tally")).toHaveTextContent("13 pass · 6 fail · 3 not evaluated");
    const heel = document.querySelector('tr[data-criterion="heel"]');
    expect(heel).toHaveAttribute("data-status", "fail");
    expect(within(heel as HTMLElement).getByText("FAIL")).toBeInTheDocument();
  });

  it("switches the shared theme between dark and light", async () => {
    const user = userEvent.setup();
    const { container } = await renderLaboratory();
    const shell = container.querySelector(".wb-shell");

    expect(shell).toHaveAttribute("data-theme", "dark");
    await user.click(screen.getByRole("button", { name: /Lights up · Toggle color theme/ }));
    expect(shell).toHaveAttribute("data-theme", "light");
  });

  it("binds readiness to the preflighted configuration, executes, and reopens the verified run", async () => {
    const service = scriptedRunService({ runningReads: 0 });
    await renderLaboratory(WORKSPACE_ID, undefined, service);
    const user = userEvent.setup();
    const folios = screen.getByRole("navigation", { name: "Folios" });
    await user.click(within(folios).getByRole("button", { name: /Study & Runs/ }));
    await screen.findByRole("heading", { name: "Study & model" });

    const execute = screen.getByRole("button", { name: "Execute run" });
    expect(execute).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "Preflight" }));
    expect(await screen.findByText("Ready — admitted by preflight")).toBeInTheDocument();
    expect(execute).toBeEnabled();

    const descent = screen.getByLabelText("Intended descent duration");
    await user.clear(descent);
    await user.type(descent, "1.8");
    expect(execute).toBeDisabled();
    expect(screen.getByText(/for an earlier configuration/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Preflight" }));
    await waitFor(() => expect(execute).toBeEnabled());
    const preflights = service.state.requests.filter(
      (request) => request.path === "/runs/preflight",
    );
    expect(preflights).toHaveLength(2);
    expect(
      (preflights[1]?.body as { values: Record<string, number> }).values[
        "f.squat.descent-duration"
      ],
    ).toBeCloseTo(1.8, 6);

    await user.click(execute);
    const inspect = await screen.findByRole("button", { name: "Inspect evidence" });
    expect(screen.getByText(/executed, sealed, normalized, verified and assessed/)).toBeInTheDocument();
    await user.click(inspect);
    expect(await screen.findByRole("heading", { name: "Chain of provenance" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: new RegExp(`Run ${NOMINAL_RUN_ID}`) })).toBeInTheDocument();
  });

  it("reopens a verified run in a fresh session and replays it from its sealed evidence", async () => {
    const service = scriptedRunService({ alreadyRun: true });
    await renderLaboratory(WORKSPACE_ID, undefined, service);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: /Study & Runs/ }));
    const runs = await screen.findByRole("table", { name: "Runs" });
    const play = within(runs).getByRole("button", { name: `Play ${NOMINAL_RUN_ID}` });
    expect(play).toBeEnabled();
    await user.click(play);
    await screen.findByTestId("stage-hud");
    await waitFor(() => {
      const provenance = screen.getByLabelText("Provenance");
      expect(provenance).toHaveTextContent(/workspace run/);
      expect(provenance).toHaveTextContent(/execution and derived bundles re-verified/);
      expect(provenance).toHaveTextContent("d3b4edafc090");
    });
    expect(
      service.state.requests.some(
        (request) => request.path === `/runs/${NOMINAL_RUN_ID}/recording`,
      ),
    ).toBe(true);
    expect(
      service.state.requests.some((request) => request.path === `/runs/${NOMINAL_RUN_ID}/model`),
    ).toBe(true);
    expect(
      service.state.requests.some(
        (request) => request.path === `/runs/${NOMINAL_RUN_ID}/frames/pose`,
      ),
    ).toBe(true);
  });
});
