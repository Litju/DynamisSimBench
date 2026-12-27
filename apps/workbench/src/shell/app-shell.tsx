import { Commands } from "./commands";
import { Link, useRouterState } from "@tanstack/react-router";

import { useLayoutEffect, type ReactNode } from "react";
import { Moon, Sun } from "lucide-react";
import { Mark } from "../ui/mark";
import { useUiStore, type WorkbenchMode } from "../store/ui";

import { workspaceContext } from "./modules";
import { ModulesMenu } from "./modules-menu";
import { RuntimeStatus } from "./runtime-status";

const modes: [WorkbenchMode, string][] = [
  ["study", "Study & Model"],
  ["lab", "Simulation Laboratory"],
  ["analysis", "Analysis & VVUQ"],
  ["evidence", "Evidence & Provenance"],
];

export function AppShell({ children }: { children: ReactNode }) {
  const { mode, setMode, theme, toggleTheme } = useUiStore();
  const pathname = useRouterState({ select: (state) => state.location.pathname });
  const search = useRouterState({ select: (state) => state.location.search });
  const onLaboratory = pathname === "/laboratory";
  // The opaque workspace the shell is in, so moving between its views never drops it.
  const workspaceId = workspaceContext(pathname, search);
  // The scientific contexts switch the workspace route's view; nowhere else do they act.
  const onWorkspace = /^\/workspace\/[^/]+\/?$/.test(pathname);
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    return () => { delete document.documentElement.dataset.theme; };
  }, [theme]);

  return (
    <div className="wb-shell" data-theme={theme} data-route={onLaboratory ? "laboratory" : "workbench"}>
      <a className="wb-skip" href="#work-area" onClick={(event) => { event.preventDefault(); document.getElementById("work-area")?.focus(); }}>Skip to content</a>
      <header className="wb-header">
        <div className="wb-brand">
          <Mark /><strong>DynamisSimBench</strong>
          <span className="sr-only">Simulation diagnosis &amp; benchmarking workbench</span>
        </div>

        <ModulesMenu />
        <Commands workspaceId={workspaceId} />

        <RuntimeStatus className="ml-auto" />

        <button
          className="wb-theme"
          type="button"
          onClick={toggleTheme}
          aria-label={theme === "dark" ? "Lights up · Toggle color theme" : "Lights down · Toggle color theme"}
          title={theme === "dark" ? "Switch to light" : "Switch to dark"}
        >
          {theme === "dark" ? <Sun size={16} aria-hidden /> : <Moon size={16} aria-hidden />}
          <span>{theme === "dark" ? "Lights up" : "Lights down"}</span>
        </button>
      </header>

      {onWorkspace && (
        <nav className="wb-modebar" aria-label="Scientific contexts">
          {modes.map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={mode === id}
              onClick={() => setMode(id)}
            >
              {label}
            </button>
          ))}
        </nav>
      )}

      <main id="work-area" tabIndex={-1}>{children}</main>

      {!onLaboratory && (
        <footer className="wb-footer">
          <span>Source authority is read-only · packaged recordings are diagnostic</span>
          <span>Verification and assessment only · no validation against measured data</span>
        </footer>
      )}
      <div className="wb-places">
        <nav className="wb-nav" aria-label="Workbench">
          <Link to="/" activeOptions={{ exact: true, includeHash: true }} activeProps={{ "data-active": "true" }}>
            Overview
          </Link>

          <Link to="/" hash="open-workspace" activeOptions={{ exact: true, includeHash: true }} activeProps={{ "data-active": "true" }}>
            Open workspace
          </Link>

          {workspaceId !== null && (
            <Link
              to="/workspace/$workspaceId"
              params={{ workspaceId }}
              activeOptions={{ exact: true }}
              activeProps={{ "data-active": "true" }}
              title={`Workspace ${workspaceId}`}
            >
              Workspace
            </Link>
          )}

          <Link
            to="/laboratory"
            search={workspaceId === null ? {} : { workspace: workspaceId }}
            activeOptions={{ includeSearch: false }}
            activeProps={{ "data-active": "true" }}
          >
            Laboratory
          </Link>
          {workspaceId !== null && (
            <Link to="/workspace/$workspaceId/experiments" params={{ workspaceId }} activeProps={{ "data-active": "true" }}>
              Experiments
            </Link>
          )}
          {workspaceId !== null && (
            <Link to="/workspace/$workspaceId/results" params={{ workspaceId }} activeProps={{ "data-active": "true" }}>
              External results
            </Link>
          )}
        </nav>
        <span className="wb-agent"><Mark width={18} /> Assistant unavailable</span>
      </div>
    </div>
  );
}
