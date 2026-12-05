"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Intake } from "../lib/draft-contracts";
import { preserveScope, takeScope } from "../lib/intake-recovery";
import SavedWorkspace from "./saved-workspace";

type Summary = {
  status: "validated";
  title: string;
  requirement_ids: string[];
  candidate_count: number;
  required_finding_count: number;
  research_started: false;
  cash_spend_allowed_usd: 0;
};

export default function Home() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const restoredNotice = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (!form.current) return;
    const restored = takeScope();
    if (!restored) return;
    for (const [name, value] of Object.entries(restored)) {
      const control = form.current.elements.namedItem(name);
      if (control instanceof HTMLInputElement || control instanceof HTMLTextAreaElement || control instanceof HTMLSelectElement) {
        control.value = value;
      }
    }
    if (restoredNotice.current) restoredNotice.current.hidden = false;
  }, []);

  function readIntake(): Intake | null {
    if (!form.current?.reportValidity()) return null;
    const data = new FormData(form.current);
    const lines = (key: string) => String(data.get(key) ?? "").split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    return {
      title: String(data.get("title") ?? ""),
      entry_point: data.get("entry_point") as Intake["entry_point"],
      candidates: lines("candidates"),
      requirements: lines("requirements").map((statement, index) => ({
        id: `requirement-${index + 1}`, statement, hard_constraint: true,
      })),
    };
  }

  async function validate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSummary(null);
    setError("");
    setBusy(true);
    const intake = readIntake();
    if (!intake) { setBusy(false); return; }
    try {
      const response = await fetch("/api/v1/intake/validate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: AbortSignal.timeout(15000),
        body: JSON.stringify(intake),
      });
      if (!response.ok) {
        throw new Error(response.status === 422
          ? "Check your inputs: use 2–5 distinct candidates and 1–50 requirements. Titles and candidate names must be under 201 characters; each requirement must be under 2,001."
          : "The scope check is unavailable. Confirm that the local API is running and try again.");
      }
      setSummary(await response.json() as Summary);
    } catch (cause) {
      setError(cause instanceof Error && cause.name !== "TimeoutError" && cause.name !== "TypeError"
        ? cause.message : "Could not reach the scope check. Confirm that the local API is running and try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main>
      <header><span className="brand">AI Technical Vendor Intelligence</span><span className="badge">Local preview</span></header>
      <section className="intro">
        <p className="eyebrow">Start with the decision</p>
        <h1>What does your technology need to prove?</h1>
        <p>Define the candidates and requirements first. Every requirement will need an evidence-backed verdict for each candidate.</p>
      </section>
      <SavedWorkspace readIntake={readIntake} beforeSignIn={() => {
        if (form.current) preserveScope(form.current);
      }} />
      <div className="workspace">
        <form ref={form} onSubmit={validate} onChange={() => setSummary(null)}>
          <h2>Assessment scope</h2>
          <p ref={restoredNotice} role="status" hidden>Your unsaved scope was restored. Save a draft to keep it in your project.</p>
          <p className="help">Unsaved inputs can be restored in this tab for 30 minutes after starting sign-in.</p>
          <label htmlFor="title">Decision title</label>
          <input id="title" name="title" required maxLength={200} placeholder="For example, choose a database for our application" />
          <label htmlFor="entry_point">Starting point</label>
          <select id="entry_point" name="entry_point" defaultValue="comparison">
            <option value="comparison">Compare named technologies</option>
            <option value="new_application">Plan a new application</option>
            <option value="existing_stack">Review an existing stack</option>
          </select>
          <label htmlFor="candidates">Candidates</label>
          <p id="candidate-help" className="help">Enter 2–5 distinct products or deployment options, one per line.</p>
          <textarea id="candidates" name="candidates" required rows={4} maxLength={1100} aria-describedby="candidate-help" />
          <label htmlFor="requirements">Requirements</label>
          <p id="requirement-help" className="help">One requirement per line. This first preview treats each as a hard constraint.</p>
          <textarea id="requirements" name="requirements" required rows={6} maxLength={102000} aria-describedby="requirement-help" />
          <button disabled={busy} type="submit">{busy ? "Checking scope…" : "Check assessment scope"}</button>
          {error && <p role="alert" className="error">{error}</p>}
        </form>
        <aside aria-label="Scope check result" aria-live="polite" aria-busy={busy}>
          <h2>{summary ? "Scope validated" : "A clear scope comes first"}</h2>
          {summary ? <>
            <p className="result-title">{summary.title}</p>
            <dl>
              <div><dt>Candidates</dt><dd>{summary.candidate_count}</dd></div>
              <div><dt>Requirements</dt><dd>{summary.requirement_ids.length}</dd></div>
              <div><dt>Findings to investigate</dt><dd>{summary.required_finding_count}</dd></div>
            </dl>
            <p>No research has started. Scope validation does not save a draft.</p>
          </> : <p>Your scope check will show how many requirement–candidate findings the assessment needs.</p>}
          <div className="note"><h3>Evidence before conclusions</h3><p>Findings will be met, unmet, unknown, or conflicting. Missing evidence stays unknown.</p></div>
          <p className="help">Scope checks and saved drafts are available. Model calls and MCP research are upcoming slices. No model or tool charges are incurred.</p>
        </aside>
      </div>
      <footer>Use public or synthetic information only. Do not enter employer or confidential material.</footer>
    </main>
  );
}
