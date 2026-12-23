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
          <RuntimeStatus className="flex-wrap gap-2" />
        </section>
      </header>

      <div className="grid overflow-hidden rounded-lg border border-line bg-panel md:grid-cols-[1.15fr_1fr]">
        <section
          id="open-workspace"
          aria-labelledby="open-workspace-heading"
          className="min-w-0 scroll-mt-4 p-5 lg:p-8"
        >
          <p className="mb-2 font-mono text-xs uppercase tracking-widest text-accent">Local project</p>
          <h2 id="open-workspace-heading" className="mb-3 font-display text-3xl">
            Open workspace
          </h2>
          {client === null ? (
            <p className="text-sm text-ink-2">
              A ready local API session is required to open a workspace. Launch DynamisBench
              from the desktop app to connect to your local files.
            </p>
          ) : (
            <OpenWorkspaceForm client={client} />
          )}
        </section>

        <section
          aria-labelledby="laboratory-heading"
          className="flex flex-col items-start gap-3 border-t border-line bg-panel-2 p-5 md:border-t-0 md:border-l lg:p-8"
        >
          <p className="font-mono text-xs uppercase tracking-widest text-accent">Reference study</p>
          <h2 id="laboratory-heading" className="font-display text-3xl">Biomechanics laboratory</h2>
          <p className="text-sm leading-relaxed text-ink-2">
            Replay a MuJoCo barbell back squat in 3D. Scrub the timeline to inspect joint motion
            alongside synchronized signals, then compare the reference repetition with a
            different timestep or either ablation.
          </p>
          <p className="mb-2 border-l-2 border-line-2 pl-3 text-xs leading-relaxed text-ink-3">
            These four packaged recordings are diagnostics. The synthetic model has no
            validation against measured human motion.
          </p>
          <Link
            to="/laboratory"
            className="mt-auto rounded-md border border-accent px-3 py-2 text-sm font-medium text-accent hover:bg-accent-soft focus-visible:outline-2"
          >
            Open the laboratory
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
