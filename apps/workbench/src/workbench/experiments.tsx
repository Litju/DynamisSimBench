import { useEffect, useMemo, useState } from "react";
import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { ArrowRight, Download, Play, RefreshCw } from "lucide-react";
import { useApiClient } from "../session/provider";
import type { ApiClient } from "../api/client";
import { ApiClientError } from "../api/errors";
import { apiQueryKeys, studyCatalogueOptions } from "../api/queries";
import type { ExperimentCommand, ExperimentPlan } from "../api/run-types";
import { compareInputs, documentOf, download, manifest, textReport, type Revision } from "./experiment-report";
import { RunComparison } from "./run-comparison";
import "./experiments.css";

const terminal = ["completed","error","refused","canceled","failed","timed_out"];
const active = (plan: ExperimentPlan) => plan.instances.some(r => {
  const last = r.attempts.at(-1);
  return last && !terminal.includes(last.state);
});

export function ExperimentsPage() {
  const { workspaceId } = useParams({ from: "/workspace/$workspaceId/experiments" });
  const client = useApiClient();
  if (!client) return <p role="status">Open the workspace in a ready desktop session.</p>;
  return <Workbench key={workspaceId} client={client} workspace={workspaceId} />;
}

interface Snapshot extends Revision { space: string }

function useRevision(client: ApiClient, workspace: string, slot: string) {
  const cache = useQueryClient();
  const key = ["api","workspace",workspace,"experiment",slot] as const;
  const {data} = useQuery<Snapshot>({queryKey:key, queryFn:skipToken, gcTime: Infinity});
  const begun = data?.plan.instances.some(row => row.attempts.length) ?? false;
  const status = useQuery({
    queryKey: ["api","experiment-status", data?.space, data?.plan.digest],
    enabled: begun,
    queryFn: () => client.experiment(data!.space, {action:"status",digest:data!.plan.digest}),
    refetchInterval: q => q.state.data && !active(q.state.data) ? false : 1500,
  });
  const command = useMutation({
    mutationFn: async ({space, request, axes, study_id}: {space:string;request:ExperimentCommand;axes:string[];study_id:string}) => {
      const generation = cache.getQueryCache().find({queryKey:key,exact:true});
      const plan = await client.experiment(space, request);
      return {generation,snapshot:{space, axes, study_id, plan}};
    },
    onSuccess: async ({generation,snapshot}) => {
      const statusKey = ["api","experiment-status",snapshot.space,snapshot.plan.digest];
      await cache.cancelQueries({ queryKey: statusKey });
      // Session rotation clears the previous cache, even if the request completes later.
      if (!generation || cache.getQueryCache().find({queryKey:key,exact:true}) !== generation) return;
      cache.setQueryData(statusKey, snapshot.plan);
      cache.setQueryData(key,snapshot);
      void cache.invalidateQueries({queryKey:apiQueryKeys.runs(snapshot.space)});
    },
  });
  const plan = status.data ?? data?.plan;
  const running = plan && active(plan);
  useEffect(() => {
    if (data && begun && !running) void cache.invalidateQueries({queryKey:apiQueryKeys.runs(data.space)});
  }, [cache, data, begun, running]);
  return {snapshot:data && plan ? {...data, plan} : undefined, command, running, status};
}
type Controller = ReturnType<typeof useRevision>;

function Workbench({client, workspace}: {client:ApiClient;workspace:string}) {
  const cache = useQueryClient();
  const spaces = [...new Set([workspace, ...cache.getQueryCache().findAll({queryKey:["api","workspace"]})
    .filter(q=>q.state.status==="success" && q.queryKey[3]==="artifacts" && q.queryKey.length===4)
    .map(q=>String(q.queryKey[2]))])];
  const a = useRevision(client,workspace,"a");
  const b = useRevision(client,workspace,"b");
  const left = a.snapshot, right = b.snapshot;
  const diff = useMemo(()=>left && right ? compareInputs(left,right) : null,[left?.plan.digest,right?.plan.digest]);
  const portable = (s:Snapshot):Revision => ({slot:s === left ? "A" : "B", study_id:s.study_id,axes:s.axes,plan:s.plan});
  const report = left ? manifest(portable(left), right && portable(right)) : right && manifest(portable(right));
  const stale = [a,b].some(ctrl=>ctrl.command.isPending || ctrl.status.isError || ctrl.command.isError);
  return <div className="xp wb-results">
    <header className="xp-row">
      <div className="grow"><h1>Experiments</h1><p>Compare two source revisions or run a single parameter grid.</p></div>
      {report && <>
        <button disabled={stale} onClick={()=>download("experiment.txt",textReport(report))}><Download/>Report</button>
        <button disabled={stale} onClick={()=>download("experiment.json",JSON.stringify(report,null,2))}><Download/>Manifest</button>
      </>}
    </header>
    <div className="xp-pair">
      <RevisionCard name="Baseline A" client={client} spaces={spaces} controller={a}/>
      <RevisionCard name="Revision B" client={client} spaces={spaces} controller={b}/>
    </div>
    {diff && <section className="xp-card">
      <h2>Model inputs · A <ArrowRight/> B</h2>
      {diff.reasons.map(reason=><p className="xp-error" key={reason}>{reason}</p>)}
      <p>{diff.changes.length ? diff.changes.length + " changed realization fields" : "Identical realization definitions. Factor or study inputs may still differ."}</p>
      <div className="xp-diff">{diff.changes.map((line,i)=><code key={i}>{line}</code>)}</div>
    </section>}
    {([a,b] as const).map((ctrl,i)=>ctrl.snapshot &&
      <Register key={i} controller={ctrl} snapshot={ctrl.snapshot} name={i ? "Revision B" : "Baseline A"}/>)}
    <RunComparison key={[left?.space,right?.space,left?.plan.digest,right?.plan.digest].join(":")}
      client={client} spaceA={left?.space ?? right?.space ?? workspace} spaceB={right?.space ?? left?.space ?? workspace}
      left={left ? portable(left) : right && portable(right)} right={left && right && portable(right)}
      blocked={stale ? "Resolve the pending or failed request before comparing." : diff?.reasons[0]}/>
  </div>;
}

function RevisionCard({name, client, spaces, controller}: {name:string;client:ApiClient;spaces:string[];controller:Controller}) {
  const {snapshot, command, running} = controller;
  const [space,setSpace]=useState(snapshot?.space ?? spaces[0]!);
  const [selected,setSelected]=useState(snapshot?.study_id ?? "");
  const [grid,setGrid]=useState<string | null>(snapshot?.axes.join("\n") ?? null);
  const catalogue = useQuery(studyCatalogueOptions(client,space));
  const studies = catalogue.data?.studies ?? [];
  const study = studies.find(s=>s.study_id===selected) ?? studies[0];
  const axes = grid ?? (study?.factors.length ? study.factors.map(f=>f.factor_id+"="+f.nominal).join("\n") :
    study?.study_id==="study.m1.qualification" ? "f.m1.stiffness=0.9,1,1.1" : "");
  const busy = !!running || command.isPending;
  const preview = () => {
    if (!study) return;
    const lines=axes.split("\n").map(s=>s.trim()).filter(Boolean);
    command.mutate({space,axes:lines,study_id:study.study_id,request:{action:"preview",study_id:study.study_id,axes:lines}});
  };
  const model=snapshot && documentOf(snapshot.plan,"realization");
  return <section className="xp-card" aria-label={name}>
    <h2>{name}</h2>
    <label>Workspace<select disabled={busy} value={space} onChange={e=>{setSpace(e.target.value);setGrid(null);setSelected("")}}>
      {[...new Set([...spaces,space])].map(s=><option value={s} key={s}>{s===spaces[0]?"Current · ":"Open · "}{s}</option>)}
    </select></label>
    <label>Study<select disabled={busy} value={study?.study_id ?? ""} onChange={e=>{setSelected(e.target.value);setGrid(null)}}>
      {studies.map((s,i)=><option key={i} value={s.study_id}>{s.label} · {s.version}</option>)}
    </select></label>
    {catalogue.isError ? <p role="alert">Study catalogue unavailable. Reopen the workspace.</p> :
      catalogue.isPending ? <p role="status">Reading studies…</p> : !study ? <p>No valid studies found.</p> :
      !study.executable && <p>{study.reason}. Planning is available for complete definitions.</p>}
    <label>Grid · canonical units<textarea rows={Math.min(6,Math.max(2,axes.split("\n").length))} disabled={busy}
      value={axes} spellCheck={false} placeholder="factor.id=0.9,1,1.1" onChange={e=>setGrid(e.target.value)}/></label>
    <p>One factor per line. Separate levels with commas. Maximum 128 instances across all environments.</p>
    {!!study?.factors.length && <details><summary>Factor domains and units</summary>
      {study.factors.map(f=><p key={f.factor_id}>{f.factor_id} · {f.lower}–{f.upper} {f.unit}{f.display==="degree" ? " (radians)" : ""}</p>)}
    </details>}
    <button disabled={busy || !study || !axes.trim()} onClick={preview}><RefreshCw/>Preview {name}</button>
      {command.isError && <p className="xp-error" role="alert">{command.error instanceof ApiClientError
        ? command.error.apiMessage ?? command.error.message : command.error.message}</p>}
    {model && <div className="xp-snapshot"><strong>Captured · {model.identifier} @ {model.version}</strong>
      <code>{model.semantic_digest}</code>
      {!snapshot?.plan.instances.some(row => !row.exclusion) && <p>Planning only · No admitted local instances.</p>}<small>Editing the grid leaves this snapshot unchanged until preview.</small></div>}
  </section>;
}

function Register({controller, snapshot, name}:{controller:Controller;snapshot:Snapshot;name:string}) {
  const {plan,space,axes,study_id}=snapshot;
  const {command,status}=controller;
  const begun=plan.instances.some(r=>r.attempts.length);
  const allowed=plan.instances.filter(r=>!r.exclusion).length;
  const send=(request:ExperimentCommand)=>command.mutate({space,axes,study_id,request});
  const disabled=command.isPending || status.isError;
  return <section className="xp-card" aria-label={name+" grid"}>
    <div className="xp-row"><h2 className="grow">{name} · {plan.cases} {plan.cases === 1 ? "case" : "cases"} × {plan.replicates} {plan.replicates === 1 ? "replicate" : "replicates"}</h2>
      <strong>{plan.instances.length} instances · {new Set(plan.instances.map(r=>r.fingerprint)).size} fingerprints</strong>
      {!begun && <button className="wb-primary" disabled={!allowed || disabled || command.isError}
        onClick={()=>send({action:"start",study_id,axes,digest:plan.digest})}><Play/>Queue {allowed} local</button>}
      {begun && <button disabled={command.isPending} onClick={()=>void status.refetch()}>Refresh</button>}
    </div>
    <p>Plan <code>{plan.digest}</code></p>
    <p>{study_id} · Replicates start at zero. One worker at a time. Every launch repeats admission. Excluded instances stay in the manifest.</p>
    {status.isError && <p role="alert">Batch status unavailable. Refresh before acting.</p>}
    <div className="xp-table" tabIndex={0}><table><thead><tr><th>Case</th><th>Factors</th><th>Environment · seed</th><th>Fingerprint</th><th>Attempts</th></tr></thead>
    <tbody>{plan.instances.map(row=>{
      const current=row.attempts.at(-1);
      const action=current && terminal.includes(current.state) ? "retry" : "cancel";
      return <tr key={row.ordinal}><th>{row.case_id}<small>Replicate {row.replicate}</small></th>
        <td>{Object.entries(row.values).map(([k,v])=><div key={k}>{k} · {v} {row.units[k]}</div>)}</td>
        <td>{row.environment}<small>Seed {row.seed}</small></td>
        <td><details><summary>{row.fingerprint.slice(0,12)}…</summary><code>{row.fingerprint}</code></details></td>
        <td>{row.exclusion || (!current && "Planned")}
          {row.attempts.map((a,i)=><div key={i}><strong>{i+1} · {a.state}</strong> {a.run_id}<small>{a.reason}</small></div>)}
          {current && current.state!=="completed" && <button disabled={disabled || current.state==="canceling" || (action==="retry" && row.attempts.length>=8)}
            onClick={()=>send({action,digest:plan.digest,ordinal:row.ordinal,attempt:row.attempts.length})}>{action==="retry"?"Retry":"Cancel"} {row.case_id} · replicate {row.replicate}</button>}
        </td></tr>;
    })}</tbody></table></div>
  </section>;
}
