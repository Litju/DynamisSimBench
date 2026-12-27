import { expect } from "@playwright/test";
import { copyFile, mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "./support/fixtures";
import { repositoryRoot } from "./support/paths";

test("preview immutable revisions, reject incompatible inputs and export the ordered grid", async ({page,harness,network})=>{
  const root = harness.workspace.sourceRoot;
  const files = new Map<string,string>();
  for(const kind of ["study","benchmark","realization","sut","environment"]) {
    const folder=path.join(root,kind==="study"?"studies":kind==="benchmark"?"benchmarks":"realizations",kind);
    await mkdir(folder,{recursive:true});
    const target=path.join(folder,kind+".json");
    await copyFile(path.join(repositoryRoot(),"python/tests/fixtures/m1_qualification",kind+".json"),target);
    files.set(kind,target);
  }
  await page.getByLabel("Source root").fill(root);
  await page.getByLabel("Evidence root").fill(harness.workspace.evidenceRoot);
  await page.getByRole("button",{name:"Open workspace",exact:true}).click();
  await page.getByRole("navigation",{name:"Workbench"}).getByRole("link",{name:"Experiments"}).click();
  const a=page.getByRole("region",{name:"Baseline A",exact:true});
  const b=page.getByRole("region",{name:"Revision B",exact:true});
  const input=a.getByLabel(/Grid/);
  await expect(input).toHaveValue("f.m1.stiffness=0.9,1,1.1");
  await input.fill("f.m1.stiffness=0.9,0.90");
  await a.getByRole("button",{name:"Preview Baseline A"}).click();
  await expect(a.getByRole("alert")).toContainText(/duplicate/);
  await input.fill("f.m1.stiffness=1.1,0.9,1");
  await a.getByRole("button",{name:"Preview Baseline A"}).click();
  const plan=page.getByRole("region",{name:"Baseline A grid"});
  await expect(plan).toContainText("6 instances · 3 fingerprints");
  await expect(plan.getByRole("button",{name:/Queue/})).toBeDisabled();
  const model=files.get("realization")!;
  const revision=JSON.parse(await readFile(model,"utf8"));
  revision.description="Revised external model";
  revision.engine_configuration=[{name:"integrator",value:"implicitfast"}];
  revision.version="1.1.0";
  const studyPath=files.get("study")!;
  const study=JSON.parse(await readFile(studyPath,"utf8"));
  study.realizations[0].version=revision.version;
  await writeFile(studyPath,JSON.stringify(study));
  await writeFile(model,JSON.stringify(revision));
  await b.getByRole("button",{name:"Preview Revision B"}).click();
  await expect(page.locator(".xp-diff")).toContainText("Revised external model");
  await expect(page.locator(".xp-diff")).toContainText("implicitfast");
  await expect(b.locator(".xp-snapshot")).toContainText("1.1.0");
  const digestA=await a.locator(".xp-snapshot code").innerText();
  const digestB=await b.locator(".xp-snapshot code").innerText();
  expect(digestA).not.toBe(digestB);
  for(const name of ["Report","Manifest"]) {
    const wait=page.waitForEvent("download");
    await page.getByRole("button",{name,exact:true}).click();
    const file=await wait;
    const data=await readFile(await file.path(),"utf8");
    expect(data).toContain(digestA);
    expect(data).toContain(digestB);
    expect(data).not.toContain(harness.sidecar.credential);
    expect(data).not.toContain(root);
    if(name==="Manifest"){
      const saved=JSON.parse(data);
      expect(saved.revisions).toHaveLength(2);
      expect(saved.revisions[0].plan.instances).toHaveLength(6);
      expect(saved.revisions[0].plan.instances[0].seed).toBe("11");
    }
    await file.delete();
  }
  const benchmark=files.get("benchmark")!;
  const changed=JSON.parse(await readFile(benchmark,"utf8"));
  changed.description="Different assessment basis";
  await writeFile(benchmark,JSON.stringify(changed));
  await b.getByRole("button",{name:"Preview Revision B"}).click();
  await expect(page.getByText(/Benchmark definitions differ/)).toBeVisible();
  await page.setViewportSize({width:600,height:900});
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(600);
  expect(network.offenses).toEqual([]);
});
