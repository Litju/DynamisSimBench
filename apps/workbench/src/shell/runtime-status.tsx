/**
 * The runtime status surface: the shell's answer to "is there an API, and is it usable?".
 *
 * It is the one place the frontend asks the application anything on its own, and it asks
 * exactly one question — `GET /api/v1/info` — through the session's typed client, using the
 * same query factory a route loader would: the surface that reads this state and whatever
 * later invalidates it address one key.
 *
 * The read and the session are deliberately separate inputs to [`runtimeState`]: a session
 * that is ready and an API that is being read are two different facts, and the states that
 * describe them are different states.
 */

import { useQuery } from "@tanstack/react-query";

import { apiInfoOptions } from "../api/queries";
import { useSession } from "../session/provider";
import { Badge } from "../ui/badge";
import { cn } from "../ui/cn";
import { runtimeState, type InfoState } from "./runtime-state";

export function RuntimeStatus({ className }: { className?: string }) {
  const { session, client } = useSession();
  const query = useQuery(apiInfoOptions(client));
  const state = runtimeState(session, infoStateOf(query.status, query.data, query.error));

  return (
    <div
      data-runtime-state={state.id}
      title={state.detail}
      className={cn("flex min-w-0 items-center gap-3", className)}
    >
      <Badge tone={state.tone}>{state.label}</Badge>
      <p className="truncate text-xs text-slate-500">{state.detail}</p>
    </div>
  );
}

function infoStateOf(
  status: "pending" | "error" | "success",
  data: { application: string; version: string; api_version: string } | undefined,
  error: unknown,
): InfoState {
  if (status === "success" && data !== undefined) {
    return {
      status: "success",
      application: data.application,
      version: data.version,
      apiVersion: data.api_version,
    };
  }

  if (status === "error") {
    return { status: "error", error };
  }

  return { status: "pending" };
}
