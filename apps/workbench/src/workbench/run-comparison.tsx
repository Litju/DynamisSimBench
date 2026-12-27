import { useLayoutEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ApiClient } from "../api/client";
import type { RunEvidenceResponse, RunEntry } from "../api/run-types";
import { runEvidenceOptions, runListOptions } from "../api/queries";
import { LabDataProvider, useAcceptedLabData, type LabData } from "../laboratory/data";
import { usePlaybackClock } from "../laboratory/clock";
import { useLaboratoryStore } from "../laboratory/store";
import { Timeline } from "../laboratory/timeline";
import { Stage } from "../laboratory/stage/stage";
import { Plot } from "../laboratory/plot";
import { association, compatibleTraces, download, manifest, textReport, type Revision } from "./experiment-report";

interface Props {
  client: ApiClient;
  spaceA: string;
  spaceB: string;
  left: Revision | undefined;
  right: Revision | undefined;
  blocked: string | undefined;
}

function RunSelect({name, runs, value, onChange}: {
  name:string; runs:readonly RunEntry[]; value:string; onChange:(id:string)=>void;
}) {
  return <label>{name}
    <select value={value} onChange={event=>onChange(event.target.value)}>
      <option value="">Select a sealed run</option>
      {runs.map(r=><option key={r.run_id} value={r.run_id} disabled={r.status!=="verified"}>
        {r.run_id} · {r.case_id || "No derived case"} · {r.status}
      </option>)}
    </select>
  </label>;
}

export function RunComparison(props: Props) {
  const {client,spaceA,spaceB}=props;
  const [a,setA]=useState("");
  const [b,setB]=useState("");
  const listA=useQuery(runListOptions(client,spaceA)), listB=useQuery(runListOptions(client,spaceB));
  const valid=(rows:readonly RunEntry[]|undefined,id:string)=>rows?.some(row=>row.run_id===id && row.status==="verified");
  return <section className="xp-card" aria-label="Synchronized comparison">
    <div className="xp-row"><h2 className="grow">Compare sealed runs</h2>
      <button onClick={()=>{void listA.refetch();if(spaceB!==spaceA)void listB.refetch()}}>Refresh runs</button>
    </div>
    <div className="xp-pair">
      <RunSelect name="Run A" runs={listA.data?.runs??[]} value={a} onChange={setA}/>
      <RunSelect name="Run B" runs={listB.data?.runs??[]} value={b} onChange={setB}/>
    </div>
    {listA.isError||listB.isError ? <p role="alert">Unable to reverify the run list.</p> :
      !a||!b ? <p>Select two verified runs to inspect their common canonical quantity. Both lists use the current workspace until you capture revisions.</p> :
      spaceA===spaceB && a===b ? <p role="alert">Choose two distinct runs.</p> :
      !valid(listA.data?.runs,a)||!valid(listB.data?.runs,b) ? <p role="alert">An execution no longer verifies. Refresh or select another pair.</p> :
      props.blocked ? <p role="alert">{props.blocked}</p> :
      <Pair key={[spaceA,spaceB,a,b].join(":")} {...props} a={a} b={b}/>}
  </section>;
}

type Evidence = RunEvidenceResponse;

function Pair({client,spaceA,spaceB,a,b,left,right}:Props & {a:string;b:string}) {
  const x=useQuery(runEvidenceOptions(client,spaceA,a));
  const y=useQuery(runEvidenceOptions(client,spaceB,b));
  if (x.isError || y.isError) return <p role="alert">Evidence read failed. No comparison is available.</p>;
  if (!x.data || !y.data || x.isFetching || y.isFetching || x.isPaused || y.isPaused)
    return <p role="status">Re-verifying both evidence chains…</p>;
  const first=x.data, second=y.data;
  const reason=compatibleTraces(first,second);
  if (reason) return <p role="alert">{reason}</p>;
  if (!association(left,first)||!association(right ?? left,second)) {
    return <p role="alert">The run identity or attempt does not belong to its selected grid.</p>;
  }
  const result=left && manifest(left,right,[first,second]);
  return <>
    <ReplayPair client={client} spaceA={spaceA} spaceB={spaceB} a={first} b={second}>
      {result ? <div className="xp-row">
        <button onClick={()=>download("comparison.json",JSON.stringify(result,null,2))}>Save comparison manifest</button>
        <button onClick={()=>download("comparison.txt",textReport(result))}>Save comparison report</button>
      </div> : <p>Preview the corresponding grid to export the reproducible comparison.</p>}
    </ReplayPair>
    <div className="xp-pair">{[first,second].map((run,i)=><section key={i}>
      <h3>{i ? "B" : "A"} · {run.run_id}</h3>
      <p>{association(i ? right ?? left : left,run)}</p>
      <code>{run.provenance?.execution_fingerprint}</code>
      <details open><summary>Verification and mechanical checks</summary>
        <div className="xp-table"><table><tbody>
          {[...run.verification,...run.adapter_checks,...run.metrics].map((c,j)=><tr key={j}>
            <th>{c.label}</th><td>{c.value ?? "—"} {c.unit}</td>
            <td>{c.status==="not_evaluated" ? "Inconclusive" : c.status}</td>
          </tr>)}
        </tbody></table></div>
      </details>
    </section>)}</div>
    <p>Published checks apply to the individual runs. A two-run difference cannot establish convergence or uncertainty. No empirical validation or sensitivity classification is supported here.</p>
  </>;
}

function ReplayPair({client,spaceA,spaceB,a,b,children}:Pick<Props,"client"|"spaceA"|"spaceB"> & {a:Evidence;b:Evidence;children: React.ReactNode}) {
  const first=useAcceptedLabData(client,{source:"run",id:a.run_id},spaceA);
  const second=useAcceptedLabData(client,{source:"run",id:b.run_id},spaceB);
  const trace=a.canonical_trace!, other=b.canonical_trace!;
  const series=useMemo(()=>{
    const t=Float64Array.from(trace.samples,s=>s.t);
    const x=Float64Array.from(trace.samples,s=>s.value);
    const y=Float64Array.from(other.samples,s=>s.value);
    return {t,x,y,delta:y.map((v,i)=>v-x[i]!)};
  },[trace,other]);
  const aligned=(d:LabData|null,e:Evidence)=>d?.recording.trajectory_sha256===e.provenance?.trajectory_sha256 &&
    d && d.ref.id===e.run_id && [d.frames.pose,d.frames.kinematics,d.frames.kinetics].every(table =>
      table.t.length===series.t.length && table.t.every((v,i)=>v===series.t[i]));
  if (first.pending.status==="loading" || second.pending.status==="loading") return <p role="status">Reading verified scene frames…</p>;
  if (first.pending.status==="error" || second.pending.status==="error" ||
      !aligned(first.data,a) || !aligned(second.data,b) || !first.data || !second.data)
    return <p role="alert">Scene identity or sample grid unavailable. Linked replay is withheld.</p>;
  return <><Synchronized first={first.data} second={second.data} {...series} unit={trace.unit} label={trace.label}/>{children}</>;
}

function Synchronized({first,second,t,x,y,delta,unit,label}: {
  first:LabData;second:LabData;t:Float64Array;x:Float64Array;y:Float64Array;delta:Float64Array;unit:string;label:string;
}) {
  const period=first.recording.sample_period_s, duration=t[t.length-1]!;
  useLayoutEffect(()=>{
    const store=useLaboratoryStore.getState();
    const previous={time:store.time,timebase:store.timebase};
    store.pause();
    store.setTimebase({period,duration,count:t.length});
    store.seekFrame(0);
    return ()=>{store.pause();store.setTimebase(previous.timebase);store.seek(previous.time)};
  },[period,duration,t.length]);
  usePlaybackClock();
  return <div className="xp-scenes lab">
    <div className="xp-pair">{[first,second].map((value,i)=>
      <div key={i}><h3>{i?"B":"A"} · {value.ref.id}</h3><LabDataProvider value={value}><Stage comparison/></LabDataProvider></div>
    )}</div>
    <LabDataProvider value={first}><Timeline/></LabDataProvider>
    <p>Clock and phase markers follow A. Both trajectories use the same timestamps. No interpolation.</p>
    <div className="xp-pair">
      <Plot title={label} unit={unit} duration={duration} t={t} spans={[]} digits={5} series={[
        {key:"a",label:"A",values:x,color:"var(--dy-ember)"},{key:"b",label:"B",values:y,color:"var(--dy-iris)",dashed:true}]}/>
      <Plot title="Residual · B − A" unit={unit} duration={duration} t={t} spans={[]} digits={7}
        series={[{key:"residual",label:"B − A",values:delta,color:"var(--dy-plum)"}]}/>
    </div>
  </div>;
}
