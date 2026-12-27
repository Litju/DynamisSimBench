import { useState } from "react";
import { useLabData, useRecordingSet } from "./data";
import { sameRef } from "./sources";
import { useLaboratoryStore } from "./store";
import { Plot } from "./plot";
import { measure, residual } from "./window-analysis";

const channels = [
  ["kinematics", "knee_flexion_l.angle_deg", "Left knee flexion", "deg"],
  ["kinematics", "hip_flexion_l.angle_deg", "Left hip flexion", "deg"],
  ["kinematics", "ankle_dorsiflexion_l.angle_deg", "Left ankle dorsiflexion", "deg"],
  ["kinetics", "knee_flexion_l.torque_nm", "Left knee torque (signed)", "N·m"],
  ["kinetics", "grf_left.z", "Left vertical force", "N"],
  ["kinetics", "grf_right.z", "Right vertical force", "N"],
  ["kinetics", "actuator_power_w", "Actuator power", "W"],
  ["kinetics", "cop_margin_m", "CoP margin", "m"],
] as const;

function download(name: string, type: string, data: string) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([data], { type }));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

export function SignalReview() {
  const { recording, frames, entries, client, ref, index } = useLabData();
  const [channel, setChannel] = useState(0);
  const [candidate, setCandidate] = useState("");
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(recording.frame_count - 1);
  const [group, name, title, unit] = channels[channel]!;
  const table = frames[group];
  const t = table.t;
  const y = table.columns.get(name);
  const choices = entries.filter(e => e.playable && e.ref.source === "dataset" && !sameRef(ref, e.ref));
  const other = choices.find(e => e.ref.id === candidate);
  const comparison = useRecordingSet(client, other?.ref ?? null, [group]);
  const second = comparison.tables[group];
  const b = second?.columns.get(name);
  const delta = y && second && b ? residual(t, y, second.t, b) : null;
  const stats = y && measure(t, y, start, end);
  const difference = delta && measure(t, delta, start, end);
  const seek = useLaboratoryStore(s => s.seekFrame);
  const cursor = () => useLaboratoryStore.getState().frame;
  const exportable = y && stats && (!candidate || (difference && comparison.recording));
  function report() {
    if (!exportable) return;
    download("diagnostic-report.json", "application/octet-stream", JSON.stringify({
      schema: "diagnostic-review-v1", scope: "Packaged diagnostic recordings only",
      dataset: index.dataset_id, manifest_sha256: index.manifest_sha256, engine: index.generated_with,
      recording: recording.recording_id, trajectory_sha256: recording.trajectory_sha256,
      signal: name, unit, integral_unit: unit + "·s", statistics: stats,
      method: "Inclusive samples. Arithmetic mean and RMS. Trapezoidal integral. Zero-based frame indices.",
      comparison: candidate && comparison.recording ? { id: candidate,
        trajectory_sha256: comparison.recording.trajectory_sha256,
        residual: "primary minus comparison on identical timestamps", statistics: difference } : null,
      checks: recording.checks, work: recording.work, numerics: recording.numerics,
    }, null, 2));
  }
  function csv() {
    if (!exportable || !y) return;
    const rows = ["time_s," + name + (candidate ? ",comparison,primary_minus_comparison" : "")];
    for (let i = start; i <= end; i++) {
      rows.push([t[i], y[i], ...(candidate ? [b?.[i], delta?.[i]] : [])].join(","));
    }
    download("signal-window.csv", "text/csv;charset=utf-8", rows.join("\r\n"));
  }
  return <section className="lab-card wb-review" aria-label="Signal review">
    <div className="flex flex-wrap items-center gap-2">
      <h3 className="lab-card-title mr-auto">Signal review</h3>
      <button disabled={!exportable} onClick={csv}>Export CSV</button>
      <button disabled={!exportable} onClick={report}>Diagnostic report · JSON</button>
    </div>
    <div className="flex flex-wrap gap-2">
      <select aria-label="Signal" value={channel} onChange={e => setChannel(Number(e.target.value))}>
        {channels.map((c,i) => <option key={c[1]} value={i}>{c[2]} · {c[3]}</option>)}
      </select>
      <select aria-label="Comparison recording" value={candidate} onChange={e => setCandidate(e.target.value)}>
        <option value="">Single recording</option>
        {choices.map(e => <option key={e.ref.id} value={e.ref.id}>{e.label}</option>)}
      </select>
      <button onClick={() => setStart(cursor())}>Set start at cursor</button>
      <button onClick={() => setEnd(cursor())}>Set end at cursor</button>
      <button onClick={() => { setStart(0); setEnd(t.length - 1); }}>Full interval</button>
    </div>
    {y && <div style={{ height: 230 }}>
      <Plot title={title} t={t} unit={unit} duration={t[t.length - 1]!} spans={recording.phase_spans}
        series={[{ key: "primary", label: recording.label, values: y, color: "var(--codex-lapis)" },
          ...(delta && other ? [{ key: "other", label: other.label, values: b, color: "var(--codex-sanguine)" }] : [])]} />
    </div>}
    {candidate && !difference && <p role="status">Comparison unavailable until both signals have identical time grids and a valid interval.</p>}
    {!stats ? <p role="status">Choose a signal with finite samples and an end after the start.</p> : <>
      <p>{stats.start_s.toFixed(3)} – {stats.end_s.toFixed(3)} s · {stats.count} samples · {unit}</p>
      <div className="flex flex-wrap items-center gap-3 font-mono">
        <button onClick={() => seek(stats.minFrame)}>Min {stats.min.toPrecision(5)} ↗</button>
        <button onClick={() => seek(stats.maxFrame)}>Max {stats.max.toPrecision(5)} ↗</button>
        <span>Mean {stats.mean.toPrecision(5)}</span><span>RMS {stats.rms.toPrecision(5)}</span>
        <span>Integral {stats.integral.toPrecision(5)} {unit}·s</span>
      </div>
      {difference && <p>Primary − comparison · mean difference {difference.mean.toPrecision(5)} {unit} · RMS difference {difference.rms.toPrecision(5)} {unit}</p>}
      <p className="lab-marginal">Statistics use the selected interval, including both endpoints. The integral uses the trapezoidal rule. Published checks in the report cover the full recording.</p>
    </>}
  </section>;
}
