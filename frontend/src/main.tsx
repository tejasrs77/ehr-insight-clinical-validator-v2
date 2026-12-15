import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Link, NavLink, Route, Routes } from "react-router-dom";
import { label } from "./api";
import { Provider, useSession, useAction, Panel, Loading, useData } from "./session";
import { Assistant, Chart, DocumentViewer, Patients, Review, Runs } from "./charts";
import "./style.css";

const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 5000 } } });

function Login() {
  const { login, demoLogin, isPublicDemo, answeringMode } = useSession();
  const action = useAction();
  return <div className="login"><aside><span className="mark" aria-hidden>+</span><strong>EHR Insight</strong>
    <h1>Clinical records and evidence review</h1><p>Inspect chart entries, source documents, and validation findings.</p></aside>
    <main>{isPublicDemo ? <section><h2>Interactive synthetic demo</h2>
      <p>Launch an isolated demo workspace with 10 synthetic charts, PostgreSQL + pgvector hybrid RAG, LangGraph validation, bundled document ingestion, and {answeringMode} inference. For educational demonstration only — not a clinical decision system.</p>
      <button disabled={action.busy} onClick={() => void action.run(demoLogin)}>{action.busy ? "Opening demo…" : "Open interactive demo"}</button>
      {action.notice}
      <details><summary>Credentialed sign-in</summary>
        <form className="bare" onSubmit={(event) => {
          event.preventDefault();
          const data = Object.fromEntries(new FormData(event.currentTarget));
          void action.run(() => login(data));
        }}><label>Username<input name="username" autoComplete="username" required /></label>
          <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
          <button className="secondary" disabled={action.busy}>Sign in</button></form>
      </details>
    </section> : <form onSubmit={(event) => {
      event.preventDefault();
      const data = Object.fromEntries(new FormData(event.currentTarget));
      void action.run(() => login(data));
    }}><h2>Sign in</h2><label>Username<input name="username" autoComplete="username" required /></label>
      <label>Password<input name="password" type="password" autoComplete="current-password" required /></label>
      <button disabled={action.busy}>Sign in</button>{action.notice}</form>}</main></div>;
}

function Overview() {
  const { session } = useSession();
  const patient = useData<{ patients: string[] }>(session?.user.role === "auditor" ? null : "/patients");
  const queue = useData<unknown[]>(session?.user.role === "auditor" ? null : "/workflows?pending_only=true");
  const config = useData<Record<string, string>>("/config");
  return <Panel title="Workspace overview" description="Open an assigned chart, review validation findings, or inspect system activity.">
    <div className="tiles">{session?.user.role !== "auditor" && <>
      <Link to="/patients"><small>Assigned charts</small><strong>{patient.data?.patients.length ?? "—"}</strong></Link>
      <Link to="/review"><small>Awaiting review</small><strong>{queue.data?.length ?? "—"}</strong></Link></>}
      <Link to="/settings"><small>Environment</small><strong>{config.data?.mode ?? "—"}</strong></Link>
    </div>{(patient.error || queue.error || config.error) && <Loading error={patient.error || queue.error || config.error} />}
  </Panel>;
}

function DataTable({ data }: { data: Record<string, string | number | null>[] }) {
  const keys = Object.keys(data[0] ?? {});
  return data.length ? <div className="table"><table><thead><tr>{keys.map((key) => <th key={key}>{label(key)}</th>)}</tr></thead>
    <tbody>{data.map((item, i) => <tr key={i}>{keys.map((key) => <td key={key}>{typeof item[key] === "number" ? Number(item[key]).toLocaleString(undefined, { maximumFractionDigits: 3 }) : item[key] ?? "—"}</td>)}</tr>)}</tbody></table></div> : <p>No entries yet.</p>;
}

type Report = { cases: number; mode: string; retrieval: Record<string, Record<string, number>>; answers: Record<string, number>; workflow: Record<string, number> };

function Evaluation({ performance = false }: { performance?: boolean }) {
  const data = useData<{ report?: Report }>("/evaluation");
  const report = data.data?.report;
  return <Panel title={performance ? "Model performance" : "Evaluation results"} description="Measurements from the latest local synthetic run.">
    {!data.data ? <Loading error={data.error} /> : !report ? <p>Run the local evaluation to populate this page.</p> : <>
      <p>{report.cases} synthetic cases · {label(report.mode)}</p>
      <DataTable data={Object.entries(report.retrieval).map(([strategy, scores]) => ({
        strategy: label(strategy), ...Object.fromEntries(Object.entries(scores).filter(([key]) => key.includes("ms") === performance)),
      }))} />
      {!performance && <><h2>Answer checks</h2><DataTable data={[report.answers]} />
        <h2>Workflow checks</h2><DataTable data={[report.workflow]} /></>}
    </>}
  </Panel>;
}

function Details({ audit = false }: { audit?: boolean }) {
  const data = useData<Record<string, string | number>[] | Record<string, string | number>>(audit ? "/audit" : "/config");
  return <Panel title={audit ? "Audit log" : "Settings"} description={audit ? "Recent recorded actions and request IDs." : "Runtime settings for the current workspace."}>
    {data.data ? <DataTable data={Array.isArray(data.data) ? data.data : Object.entries(data.data).map(([setting, value]) => ({ setting: label(setting), value }))} /> : <Loading error={data.error} />}
  </Panel>;
}

function Shell() {
  const { session, loading, logout, isPublicDemo, answeringMode } = useSession();
  const action = useAction();
  const [theme, setTheme] = useState(localStorage.getItem("ehr-theme") ?? "light");
  document.documentElement.dataset.theme = theme;
  if (loading) return <main><Loading /></main>;
  if (!session) return <Login />;
  const canRead = session.user.role !== "auditor";
  const canAudit = session.user.role !== "clinician" || Boolean(session.user.demo_workspace);
  const nav = [["/", "Overview"], ...(canRead ? [["/patients", "Patients"], ["/assistant", "Clinical assistant"], ["/findings", "Validation findings"], ["/review", "Review queue"]] : []),
    ...(canAudit ? [["/evaluation", "Evaluation"], ["/performance", "Model performance"], ["/audit", "Audit log"]] : []), ["/settings", "Settings"]];
  return <div className="shell">
    <a className="skip" href="#workspace">Skip to content</a>
    <aside><Link to="/" className="brand"><span className="mark" aria-hidden>+</span><strong>EHR Insight<small>Clinical workspace</small></strong></Link>
      <nav aria-label="Workspace">{nav.map(([path, title]) => <NavLink key={path} to={path} end={path === "/"}>{title}</NavLink>)}</nav>
      <div className="account"><strong>{session.user.username}</strong><small>{label(session.user.role)}</small>
        <button className="secondary" disabled={action.busy} onClick={() => void action.run(logout)}>Sign out</button></div>
    </aside>
    <div className="body"><div className="top"><span>{isPublicDemo ? `Educational synthetic demo · ${answeringMode}` : "Clinical decision support"}</span><button className="secondary" onClick={() => {
      const next = theme === "dark" ? "light" : "dark";
      localStorage.setItem("ehr-theme", next);
      setTheme(next);
    }}>{theme === "dark" ? "Light mode" : "Dark mode"}</button></div>
      <main id="workspace">{action.notice}<Routes><Route path="/" element={<Overview />} /><Route path="/login" element={<Overview />} />
        {canRead && <>
          <Route path="/patients" element={<Patients />} />
          <Route path="/patients/:patientId" element={<Chart />} />
          <Route path="/patients/:patientId/timeline" element={<Chart mode="timeline" />} />
          <Route path="/patients/:patientId/upload" element={<Chart mode="upload" />} />
          <Route path="/patients/:patientId/documents/:documentId" element={<DocumentViewer />} />
          <Route path="/patients/:patientId/workflows/:runId" element={<Review />} />
          <Route path="/assistant" element={<Assistant />} /><Route path="/findings" element={<Runs />} />
          <Route path="/review" element={<Runs pending />} />
        </>}
        {canAudit && <><Route path="/audit" element={<Details audit />} /><Route path="/evaluation" element={<Evaluation />} />
          <Route path="/performance" element={<Evaluation performance />} /></>}
        <Route path="/settings" element={<Details />} /><Route path="*" element={<p role="alert">Page unavailable for this account.</p>} />
      </Routes></main>
    </div>
  </div>;
}

createRoot(document.getElementById("root")!).render(<QueryClientProvider client={client}><BrowserRouter><Provider><Shell /></Provider></BrowserRouter></QueryClientProvider>);
