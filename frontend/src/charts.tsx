import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, NavLink, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { chartPath, label, timelineSearch } from "./api";
import type { BundledSample, ChartDocument, Citation, Patient, Response, TimelineEvent, Workflow } from "./api";
import { json, Loading, Panel, useAction, useData, useSession } from "./session";

const patientList = "/patients";
const eventTypes = ["encounter", "diagnosis", "medication", "laboratory", "procedure", "allergy", "symptom", "demographic", "document", "validation"];

export function Patients() {
  const { call } = useSession();
  const data = useData<{ records: Patient[] }>(patientList);
  const action = useAction();
  const [filter, setFilter] = useState("");
  const rows = data.data?.records.filter((item) => (item.id + " " + item.label).toLowerCase().includes(filter.toLowerCase()));
  return <Panel title="Patients" description="Open an assigned chart or create a new chart."><div className="split"><section>
    <label>Filter charts<input type="search" value={filter} onChange={(e) => setFilter(e.target.value)} /></label>
    {!rows ? <Loading error={data.error} /> : rows.length ? <ul className="rows">{rows.map((item) =>
      <li key={item.id}><Link to={chartPath(item.id)}><strong>{item.label}</strong><small>{item.id}</small></Link></li>)}</ul> : <p>No matching charts.</p>}
  </section><form onSubmit={(event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const payload = Object.fromEntries(new FormData(form));
    void action.run(async () => { await call(patientList, json(payload)); form.reset(); await data.refetch(); }, "Chart created.");
  }}><h2>Create chart</h2><label>Chart ID<input name="id" maxLength={64} required /></label>
    <label>Display label<input name="label" maxLength={100} required /></label>
    <button disabled={action.busy}>Create chart</button>{action.notice}</form></div></Panel>;
}

export function Chart({ mode }: { mode?: "upload" | "timeline" }) {
  const { patientId = "" } = useParams();
  const root = chartPath(patientId);
  const patient = useData<Patient>(root);
  const docs = useData<ChartDocument[]>(patient.data && !mode ? root + "/documents" : null);
  if (!patient.data) return <Loading error={patient.error} />;
  return <Panel title={patient.data.label} description={"Chart " + patientId}>
    <nav className="tabs" aria-label="Chart"><NavLink end to={root}>Documents</NavLink>
      <NavLink to={root + "/timeline"}>Timeline</NavLink><NavLink to={root + "/upload"}>Upload</NavLink>
      <Link to={"/assistant?patient=" + encodeURIComponent(patientId)}>Ask about chart</Link></nav>
    {mode === "upload" ? <Upload key={patientId} root={root} /> : mode === "timeline" ? <Timeline key={patientId} root={root} /> : <section>
      <h2>Source documents</h2>{!docs.data ? <Loading error={docs.error} /> : docs.data.length ? <ul className="rows">
        {docs.data.map((doc) => <li key={doc.id}><Link to={root + "/documents/" + doc.id}>
          <strong>{doc.name}</strong><small>Version {doc.version} · {doc.page_count} sections · {label(doc.status)}</small></Link></li>)}
      </ul> : <p>Upload a source document to begin.</p>}</section>}
  </Panel>;
}

function Upload({ root }: { root: string }) {
  const { call, isPublicDemo } = useSession();
  const query = useQueryClient();
  const action = useAction();
  const samples = useData<{ samples: BundledSample[] }>(isPublicDemo ? "/demo/samples" : null);
  const [selectedSample, setSelectedSample] = useState("");
  const [result, setResult] = useState<ChartDocument | null>(null);
  const activeSample = selectedSample || samples.data?.samples[0]?.id || "";
  const chosenMeta = samples.data?.samples.find((s) => s.id === activeSample);

  return <div className={isPublicDemo ? "split" : undefined}>
    <form onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const body = new FormData(form);
      setResult(null);
      void action.run(async () => {
        setResult(await call<ChartDocument>(root + "/documents", { method: "POST", body }));
        form.reset();
        await query.invalidateQueries();
      }, "Document processed.");
    }}><h2>Upload a clinical document</h2><p>{isPublicDemo ? "Upload a bundled synthetic sample (PDF, TXT, DOCX, PNG, JPEG, or JSON). Arbitrary external files are blocked in public demo mode." : "Select a PDF, TXT, DOCX, PNG, JPEG, or JSON file."}</p>
      <label>Source file<input name="file" type="file" accept=".pdf,.txt,.docx,.png,.jpg,.jpeg,.json" required /></label>
      <button disabled={action.busy}>{action.busy ? "Processing…" : "Upload and process"}</button>{action.notice}
      {result && <p><Link to={root + "/documents/" + result.id}>Open {result.name}</Link></p>}</form>
    {isPublicDemo && <section><h2>Bundled synthetic samples</h2>
      <p>Ingest a server-owned synthetic sample directly through the extraction, OCR, chunking, and pgvector indexing pipeline.</p>
      {!samples.data ? <Loading error={samples.error} /> : <>
        <label>Synthetic sample<select value={activeSample} onChange={(e) => setSelectedSample(e.target.value)}>
          {samples.data.samples.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select></label>
        {chosenMeta && <p><small>{chosenMeta.description}</small></p>}
        <div className="toolbar">
          <button type="button" disabled={action.busy || !activeSample} onClick={() => {
            setResult(null);
            void action.run(async () => {
              setResult(await call<ChartDocument>(root + "/documents/sample", json({ sample_id: activeSample })));
              await query.invalidateQueries();
            }, "Bundled synthetic document processed.");
          }}>{action.busy ? "Processing…" : "Ingest bundled sample"}</button>
        </div>
      </>}
    </section>}
  </div>;
}

function Timeline({ root }: { root: string }) {
  const [kind, setKind] = useState("");
  const [after, setAfter] = useState("");
  const [before, setBefore] = useState("");
  const data = useData<TimelineEvent[]>(root + "/timeline" + timelineSearch(kind, after, before));
  return <section><h2>Clinical timeline</h2><div className="toolbar">
    <label>Event type<select value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All events</option>
      {eventTypes.map((item) => <option key={item} value={item}>{label(item)}</option>)}</select></label>
    <label>Start date<input type="date" value={after} onChange={(e) => setAfter(e.target.value)} /></label>
    <label>End date<input type="date" value={before} onChange={(e) => setBefore(e.target.value)} /></label>
    </div>{!data.data ? <Loading error={data.error} /> : data.data.length ? <ul className="rows">{data.data.map((item, i) =>
      <li key={i}><Link to={root + (item.workflow_id ? "/workflows/" + item.workflow_id : "/documents/" + item.document_id)}>
        <strong>{item.label}</strong><small>{item.date ?? "Undated"} · {label(item.kind)}</small></Link></li>)}</ul> : <p>No matching events.</p>}</section>;
}

export function DocumentViewer() {
  const { patientId = "", documentId = "" } = useParams();
  const root = chartPath(patientId);
  const path = root + "/documents/" + documentId;
  const data = useData<ChartDocument>(path);
  const { call } = useSession();
  const action = useAction();
  const navigate = useNavigate();
  if (!data.data) return <Loading error={data.error} />;
  const doc = data.data;
  return <Panel title={doc.name} description={"Version " + doc.version + " · " + label(doc.status)}><div className="toolbar">
    <Link to={root}>Back to patient chart</Link>
    <button disabled={action.busy} onClick={() => void action.run(async () => {
      const run = await call<Workflow>(root + "/workflows", json({ document_id: documentId, request_key: documentId }));
      navigate(root + "/workflows/" + run.id);
    })}>Run validation</button>
    {doc.kind === "fhir" && <button className="secondary" onClick={() => void action.run(async () => {
      const value = await call(path + "/fhir");
      const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: "application/fhir+json" }));
      const download = document.createElement("a");
      download.href = url;
      download.download = "FHIR-bundle.json";
      download.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    })}>Export FHIR</button>}</div>{action.notice}
    {doc.pages?.map((page) => <section key={page.number}><h2>Source {page.number}</h2>
      <p>{label(page.method)}{page.confidence !== null ? " · OCR confidence " + Math.round(page.confidence) + "%" : ""}</p>
      {page.review && <p className="notice">Verify this extraction against the source.</p>}<pre>{page.text}</pre>
      {page.tables?.map((table, i) => <table key={i}><caption>Extracted table {i + 1}</caption><tbody>
        {table.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k}>{cell}</td>)}</tr>)}
      </tbody></table>)}</section>)}</Panel>;
}

function Evidence({ items, root }: { items: Citation[]; root: string }) {
  return <>{items.map((item, i) => <details key={item.id + ":" + item.start}>
    <summary>Source {i + 1} · {item.document || item.section} · {item.page ? "Page " + item.page : "Encounter"}</summary>
    <pre>{item.snippet}</pre>{item.document_id && <Link to={root + "/documents/" + item.document_id}>Open source document</Link>}
  </details>)}</>;
}

export function Assistant() {
  const { call, isPublicDemo, answeringMode } = useSession();
  const [search] = useSearchParams();
  const [selected, setSelected] = useState(search.get("patient") ?? "");
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<Record<string, { question: string; result: Response }[]>>({});
  const data = useData<{ records: Patient[] }>(patientList);
  const action = useAction();
  const id = selected ? (data.data?.records.some((item) => item.id === selected) ? selected : "") : data.data?.records[0]?.id ?? "";
  return <Panel title="Clinical assistant" description="Ask about a specific recorded entry. Check its source before relying on it."><section>
    {!data.data ? <Loading error={data.error} /> : <label>Patient chart<select value={id} disabled={action.busy} onChange={(e) => setSelected(e.target.value)}>
      {!id && <option value="">{data.data.records.length ? "Select an assigned chart" : "No assigned charts"}</option>}{data.data.records.map((item) =>
        <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>}
    <div aria-live="polite">{history[id]?.map((entry, i) => <article key={i}><strong>{entry.question}</strong>
      <p className="status">{label(entry.result.status)}</p>
      {entry.result.status === "answered" && <small>Inference: {entry.result.mode === "extractive" && answeringMode !== "extractive" ? "Extractive (emergency fallback)" : label(entry.result.mode)}</small>}
      <pre>{entry.result.llm_response}</pre>
      <Evidence items={entry.result.citations} root={chartPath(id)} />
      {entry.result.uncertainty.map((item) => <small key={item}>{item}</small>)}
      {entry.result.review_required && <p>Human review recommended.</p>}</article>)}</div>
    <form className="bare" onSubmit={(event) => {
      event.preventDefault();
      void action.run(async () => {
        const result = await call<Response>("/chat", json({ patient_id: id, messages: [{ role: "user", content: question }] }));
        setHistory((previous) => ({ ...previous, [id]: [...(previous[id] ?? []), { question, result }] }));
        setQuestion("");
      });
    }}><label>Chart question<textarea value={question} onChange={(e) => setQuestion(e.target.value)} maxLength={1500} required placeholder="Ask any free-form question about this chart's labs, medications, diagnoses, or timeline..." /></label>
      {isPublicDemo && <div className="toolbar">
        {["What potassium was recorded?", "What medications are listed?", "What was the troponin result?"].map((hint) =>
          <button key={hint} type="button" className="secondary" disabled={action.busy} onClick={() => setQuestion(hint)}>{hint}</button>)}
      </div>}
      <button disabled={action.busy || !id}>{action.busy ? "Answering…" : "Ask assistant"}</button>{action.notice}</form></section></Panel>;
}

export function Runs({ pending = false }: { pending?: boolean }) {
  const data = useData<Workflow[]>("/workflows" + (pending ? "?pending_only=true" : ""));
  return <Panel title={pending ? "Review queue" : "Validation findings"}><section>
    {!data.data ? <Loading error={data.error} /> : data.data.length ? <ul className="rows">{data.data.map((run) =>
      <li key={run.id}><Link to={chartPath(run.patient_id, "/workflows/" + run.id)}>
        <strong>{run.patient_id}</strong><small>{label(run.status)} · {run.created_at.slice(0, 10)}</small></Link></li>)}</ul>
      : <p>{pending ? "No reports are awaiting review." : "No validation reports yet."}</p>}</section></Panel>;
}

export function Review() {
  const { patientId = "", runId = "" } = useParams();
  const root = chartPath(patientId);
  const path = root + "/workflows/" + runId;
  const data = useData<Workflow>(path);
  const { call } = useSession();
  const action = useAction();
  const query = useQueryClient();
  const dialog = useRef<HTMLDialogElement>(null);
  const [decision, setDecision] = useState<Record<string, FormDataEntryValue> | null>(null);
  if (!data.data?.report) return <Loading error={data.error} />;
  const { document_id, report, status, reviews } = data.data;
  return <Panel title="Validation report" description={label(status) + " · " + report.summary}>
    <p><Link to={root + "/documents/" + document_id}>Back to source document</Link></p><div className="split"><section>
      <h2>Findings</h2>{report.findings.length ? report.findings.map((item, i) => <article key={i}>
        <strong>{label(item.code)}</strong><p>{item.message}</p>
        <Evidence items={report.evidence.filter((hit) => item.citations.includes(hit.id))} root={root} /></article>)
        : <p>No configured rules flagged this document.</p>}</section><section>
      <h2>Extracted entries</h2>{report.entities.length ? report.entities.map((item, i) => <article key={i}>
        <strong>{item.name}</strong><p>{[label(item.kind), item.value, item.unit, item.recorded_on].filter(Boolean).join(" · ")}</p>
        <Evidence items={report.evidence.filter((hit) => hit.id === item.citation_id)} root={root} /></article>)
        : <p>No supported structured entries.</p>}</section></div>
    {status === "pending_review" && <form onSubmit={(event) => {
      event.preventDefault();
      setDecision(Object.fromEntries(new FormData(event.currentTarget)));
      dialog.current?.showModal();
    }}><h2>Record a review</h2><label>Decision<select name="decision">
      <option value="approved">Approve</option><option value="rejected">Reject</option><option value="corrected">Record correction</option>
    </select></label><label>Reviewer notes<textarea name="notes" maxLength={1000} required /></label>
      <button disabled={action.busy}>Review decision</button></form>}
    <dialog ref={dialog}><h2>Confirm review decision</h2><div className="toolbar">
      <button className="secondary" onClick={() => dialog.current?.close()}>Cancel</button>
      <button onClick={() => { dialog.current?.close(); void action.run(async () => {
        await call(path + "/review", json(decision)); await query.invalidateQueries();
      }, "Review saved."); }}>Confirm</button></div></dialog>{action.notice}
    {reviews?.length ? <section><h2>Review history</h2>{reviews.map((item, i) => <article key={i}>
      <strong>{label(item.decision)}</strong><p>{item.notes}</p><small>{item.reviewed_at}</small></article>)}</section> : null}
  </Panel>;
}
