import { ArrowRight, Box, FolderOpen, Activity, Layers, FileCheck } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
/**
 * The landing route: runtime status, and the explicit open-workspace flow.
 *
 * Opening is the first operation a person performs, so it lives here rather than behind a
 * menu. The form is the only place roots are entered; once the application answers, the
 * workspace is addressed by the opaque identifier it minted and this route is no longer part
 * of the address.
 */

import { Link, createRoute } from "@tanstack/react-router";

import { useApiClient } from "../session/provider";
import { RuntimeStatus } from "../shell/runtime-status";
import { OpenWorkspaceForm } from "../workbench/open-workspace";
import { rootRoute } from "./root";

export const landingRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: LandingPage,
});

function LandingPage() {
  const client = useApiClient();
  const cache = useQueryClient().getQueryCache();
  const recent = client === null ? [] : cache.findAll({ queryKey: ["api", "workspace"] })
    .filter(q => q.state.status === "success" && q.queryKey.length === 4 && q.queryKey[3] === "artifacts")
    .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt)
    .flatMap(q => typeof q.queryKey[2] === "string" ? [q.queryKey[2]] : [])
    .slice(0, 8);

  return (
    <section className="wb-landing mx-auto w-full max-w-5xl">
      <header className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h1 className="font-display text-4xl tracking-tight">Workbench overview</h1>
        <section aria-label="Runtime status" className="min-w-0">
          <h2 className="sr-only">Local API session</h2>
          <RuntimeStatus className="flex-wrap gap-2 data-[runtime-state=ready]:hidden" />
        </section>
      </header>

      <div className="wb-start grid gap-4 md:grid-cols-[1.15fr_1fr]">
        <section
          id="open-workspace"
          aria-labelledby="open-workspace-heading"
          className="wb-start-card min-w-0 scroll-mt-4"
        >
          <p className="wb-category"><FolderOpen size={16} aria-hidden />Local project</p>
          <h2 id="open-workspace-heading" className="mb-3 font-display text-3xl">
            Open workspace
          </h2>
          {client === null ? (
            <p className="text-sm text-ink-2">
              A ready local API session is required to open a workspace. Launch DynamisSimBench
              from the desktop app to connect to your local files.
            </p>
          ) : (
            <OpenWorkspaceForm client={client} />
          )}
        </section>

        <section
          aria-labelledby="laboratory-heading"
          className="wb-start-card flex flex-col items-start gap-2"
        >
          <p className="wb-category mb-0"><Box size={16} aria-hidden />Reference study</p>
          <h2 id="laboratory-heading" className="font-display text-3xl">Biomechanics laboratory</h2>
          <p className="text-sm leading-relaxed text-ink-2">
            Replay a MuJoCo barbell back squat in 3D, then inspect the joint signals or compare recordings.
          </p>
          <nav aria-label="Reference study tools" className="wb-start-links">
            <Link to="/laboratory" search={{ folio: "atlas" }}><Layers aria-hidden />Explore model geometry<ArrowRight aria-hidden /></Link>
            <Link to="/laboratory" search={{ folio: "analysis" }}><Activity aria-hidden />Compare diagnostic signals<ArrowRight aria-hidden /></Link>
            <Link to="/laboratory" search={{ folio: "record" }}><FileCheck aria-hidden />Review checks and provenance<ArrowRight aria-hidden /></Link>
          </nav>
          <p className="text-xs leading-relaxed text-ink-3">
            These four packaged recordings are diagnostics. The synthetic model has no
            validation against measured human motion.
          </p>
          <Link
            to="/laboratory"
            className="wb-secondary mt-auto"
          >
            Open the laboratory <ArrowRight size={15} aria-hidden />
          </Link>
        </section>
      </div>
      {recent.length > 0 && (
        <nav className="mt-6" aria-label="Recent workspaces">
          <h2 className="mb-2 font-display text-2xl">Recent workspaces</h2>
          <p className="mb-3 text-xs text-ink-3">Available while cached in this desktop session.</p>
          {recent.map(id => <Link key={id} to="/workspace/$workspaceId" params={{ workspaceId: id }}
            className="block truncate border-t border-line py-2 font-mono text-sm text-accent hover:underline">{id}</Link>)}
        </nav>
      )}
    </section>
  );
}
