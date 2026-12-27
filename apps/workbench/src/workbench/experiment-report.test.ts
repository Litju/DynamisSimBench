import { describe, expect, it } from "vitest";
import { decodeExperiment, decodeRunEvidenceResponse } from "../api/run-decode";
import { RUN_EVIDENCE } from "../test/run-fixtures";
import { association, compatibleTraces, manifest, textReport } from "./experiment-report";

const source = decodeRunEvidenceResponse(RUN_EVIDENCE)!;
const digest = "a".repeat(64);
const native = "b".repeat(64);
const study = source.provenance!.definitions.study!;
const instance = {ordinal:0,case_id:"grid-0001",replicate:0,seed:"0",environment:"env.test",
  fingerprint:source.provenance!.execution_fingerprint,values:{k:1},units:{k:"1"},quantities:{k:"q.k"},exclusion:"",attempts:[]};
const input = {digest,cases:1,replicates:2,documents:["benchmark","realization","study"].map(kind=>({...study,kind,canonical_json:"{}"})),
  instances:[instance,{...instance,ordinal:1,replicate:1}]};
const revision = {study_id:study.identifier,axes:["k=1"],plan:decodeExperiment(input)!};
function evidence(id:string,value:number) {
  const file = (path:string,sha256:string)=>({path,sha256,size_bytes:1});
  const executionDigest = id.repeat(64);
  const prov={...source.provenance!,execution_evidence_digest:executionDigest};
  return {...source,run_id:id,case_id:instance.case_id,study,
    experiment:{plan_digest:digest,ordinal:1,replicate:1,attempt:2,seed:"0"},
    execution:{...source.execution,evidence_digest:executionDigest,run_id:id,files:[file("native/samples.parquet",native)]},
    derived:{...source.derived,run_id:id+"-derived",files:[file("canonical/series.parquet",digest)]},
    provenance:{...prov,execution_run_id:id,native:{"native/samples.parquet":native},canonical:{"canonical/series.parquet":digest}},
    canonical_trace:{quantity_id:"q.test",quantity_version:"1",label:"Test",description:"Synthetic test",
      unit:"1",frame_id:"joint",sign_convention:"positive",sampling_kind:"uniform",time_basis:"relative",
      transform:"identity",source:"native",rows:2,series_sha256:digest,catalogue_schema:"test",
      native_samples_sha256:native,claim:"Synthetic",limitations:[],samples:[{t:0,value:1},{t:0.01,value}]}};
}

describe("immutable experiment comparison",()=>{
  it("does not conflate a replicate, a separate attempt and a matching historical run",()=>{
    const a=evidence("a",5);
    expect(association(revision,a)).toContain("replicate 1 · attempt 2");
    expect(association(revision,{...a,experiment:{...a.experiment,ordinal:0}})).toBeNull();
    expect(association(revision,{...a,experiment:{...a.experiment,plan_digest:native}})).toMatch(/Historical/);
    expect(decodeExperiment({...input,instances:[{...instance,values:{k:Infinity}}]})).toBeNull();
    expect(decodeExperiment({...input,instances:[{...instance,ordinal:1}]})).toBeNull();
  });
  it("exports the declared residual direction, sample grid and quantity metadata",()=>{
    const a=evidence("a",5), b=evidence("b",2);
    expect(compatibleTraces(a,b)).toBeNull();
    const data=manifest(revision,revision,[a,b]);
    expect(data.samples?.[1]).toEqual({t:0.01,a:5,b:2,residual:-3});
    expect(textReport(data)).toContain("0.01\t5\t2\t-3");
    expect(textReport(data)).toContain("q.test");
  });
  it("withholds mismatched seals, sample digests, times, units and frames",()=>{
    const a=evidence("a",1);
    expect(compatibleTraces(a,{...a})).toMatch(/same sealed execution/);
    const b=evidence("b",1);
    for(const change of [{frame_id:"unknown"},{unit:"m"},{native_samples_sha256:digest},
      {series_sha256:native},{samples:[{t:0,value:1},{t:0.011,value:2}]}]){
      expect(compatibleTraces(a,{...b,canonical_trace:{...b.canonical_trace,...change}})).not.toBeNull();
    }
    expect(compatibleTraces(a,{...a,execution:{...a.execution,run_id:"b"}})).toMatch(/identity/);
    expect(compatibleTraces(a,{...a,derived:{...a.derived,valid:false}})).toMatch(/identity/);
  });
});
