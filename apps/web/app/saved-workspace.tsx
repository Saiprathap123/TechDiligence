"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import type { Draft, Intake, Page, Project } from "../lib/draft-contracts";

type Identity = { available: boolean; signed_in: boolean; email?: string | null };

export default function SavedWorkspace({ readIntake, beforeSignIn }: {
  readIntake: () => Intake | null; beforeSignIn: () => void;
}) {
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState("");
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [opened, setOpened] = useState<Draft | null>(null);
  const [projectOffset, setProjectOffset] = useState(0);
  const [draftOffset, setDraftOffset] = useState(0);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const clearWorkspace = useCallback(() => {
    setProjects([]); setProject(""); setDrafts([]); setOpened(null); setNotice("");
    setProjectOffset(0); setDraftOffset(0);
  }, []);

  const api = useCallback(async <T,>(path: string, body?: object): Promise<T> => {
    const response = await fetch(`/api/workspace/${path}`, {
      method: body ? "POST" : "GET", cache: "no-store", signal: AbortSignal.timeout(20000),
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (response.status === 401) {
      clearWorkspace(); setIdentity({ available: true, signed_in: false });
      throw new Error("Your session ended. Sign in again to continue.");
    }
    if (!response.ok) throw new Error(response.status === 422
      ? "Check your inputs: use 2–5 distinct candidates and 1–50 requirements."
      : body ? "The save could not be confirmed. Reload saved drafts before retrying; a project or draft may already exist."
        : "Could not load saved work. Try reloading the list.");
    return await response.json() as T;
  }, [clearWorkspace]);

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        const response = await fetch("/api/auth/session", { cache: "no-store", signal: AbortSignal.timeout(15000) });
        if (!response.ok) throw new Error("Sign-in is temporarily unavailable. Reload this page to try again.");
        const state = await response.json() as Identity;
        if (!active) return;
        setIdentity(state);
        if (state.signed_in) {
          const result = await api<Page<Project>>("projects?limit=20&offset=0");
          if (active) setProjects(result.items);
        }
        if (new URL(window.location.href).searchParams.get("auth") === "failed" && active) {
          setError("Sign-in did not complete. Try again after checking the provider configuration.");
          window.history.replaceState(null, "", "/");
        }
      } catch (cause) {
        if (active) setError(cause instanceof Error ? cause.message : "Could not load saved work.");
      } finally { if (active) setBusy(false); }
    }
    void load();
    return () => { active = false; };
  }, [api]);

  async function action(work: () => Promise<void>) {
    setBusy(true); setError(""); setNotice("");
    try { await work(); } catch (cause) {
      setError(cause instanceof Error && cause.name === "Error" ? cause.message
        : "The request could not be confirmed. Reload saved drafts before retrying.");
    } finally { setBusy(false); }
  }

  async function loadProjects(offset: number) {
    const result = await api<Page<Project>>(`projects?limit=20&offset=${offset}`);
    setProjects(result.items); setProjectOffset(offset); setProject(""); setDrafts([]); setOpened(null);
  }

  async function loadDrafts(id: string, offset = 0) {
    const result = await api<Page<Draft>>(`projects/${id}/assessments?limit=20&offset=${offset}`);
    setDrafts(result.items); setDraftOffset(offset);
  }

  function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const name = String(new FormData(form).get("project_name") ?? "");
    void action(async () => {
      const created = await api<Project>("projects", { name });
      setProjects(items => [created, ...items]); setProject(created.id); setOpened(null); setDrafts([]);
      setDraftOffset(0); form.reset(); setNotice("Project created.");
    });
  }

  return <section id="saved-workspace" className="saved-workspace" aria-labelledby="saved-heading" aria-busy={busy}>
    <h2 id="saved-heading">Your saved work</h2>
    {!identity?.signed_in ? <>
      <p>Sign in to save assessments and return to them later. You can check a scope below without an account.</p>
      {identity?.available && <button disabled={busy} onClick={() => void action(async () => {
        const response = await fetch("/auth/sign-in", { method: "POST", signal: AbortSignal.timeout(15000) });
        if (!response.ok) throw new Error("Sign-in is unavailable. Check the provider configuration and try again.");
        const result = await response.json() as { url: string };
        beforeSignIn();
        window.location.assign(result.url);
      })}>Sign in with GitHub</button>}
      {identity && !identity.available && <p className="help">Sign-in is not configured in this environment. See the manual setup guide.</p>}
      {!identity && busy && <p role="status">Checking sign-in…</p>}
    </> : <>
      <div className="account-row"><p>Signed in as {identity.email ?? "a GitHub user"}</p>
        <button className="secondary" disabled={busy} onClick={() => void action(async () => {
          const response = await fetch("/auth/sign-out", { method: "POST", signal: AbortSignal.timeout(15000) });
          if (!response.ok) throw new Error("Could not sign out. Try again.");
          clearWorkspace(); setIdentity({ available: true, signed_in: false });
        })}>Sign out</button></div>
      <div className="saved-columns">
        <div>
          <form onSubmit={createProject} className="inline-form">
            <label htmlFor="project_name">New project name</label>
            <input id="project_name" name="project_name" required maxLength={200} disabled={busy} />
            <button disabled={busy}>Create project</button>
          </form>
          <label htmlFor="project">Project</label>
          <select id="project" value={project} disabled={busy} onChange={event => {
            const id = event.target.value; setProject(id); setDrafts([]); setOpened(null);
            if (id) void action(() => loadDrafts(id));
          }}>
            <option value="">Select a project</option>
            {projects.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
          {!projects.length && <p className="help">No projects on this page. Create one to save your first assessment.</p>}
          <div className="actions">
            <button className="secondary" disabled={busy || projectOffset === 0} onClick={() => void action(() => loadProjects(projectOffset - 20))}>Previous projects</button>
            <button className="secondary" disabled={busy || projects.length < 20 || projectOffset >= 10000} onClick={() => void action(() => loadProjects(projectOffset + 20))}>Next projects</button>
            <button className="secondary" disabled={busy} onClick={() => void action(() => loadProjects(0))}>Reload projects</button>
          </div>
        </div>
        <div>
          <h3>Drafts in this project</h3>
          <p className="help">Save the scope form below as a new draft. Existing drafts stay unchanged. Saving starts no research.</p>
          <button disabled={busy || !project} onClick={() => {
            const intake = readIntake();
            if (!intake) return;
            void action(async () => {
              const saved = await api<Draft>(`projects/${project}/assessments`, intake);
              setOpened(saved); setNotice("Draft saved. No research has started.");
              await loadDrafts(project);
            });
          }}>Save new draft</button>
          <div className="actions">
            <button className="secondary" disabled={busy || !project} onClick={() => void action(() => loadDrafts(project))}>Reload saved drafts</button>
            <button className="secondary" disabled={busy || !project || draftOffset === 0} onClick={() => void action(() => loadDrafts(project, draftOffset - 20))}>Previous drafts</button>
            <button className="secondary" disabled={busy || !project || drafts.length < 20 || draftOffset >= 10000} onClick={() => void action(() => loadDrafts(project, draftOffset + 20))}>Next drafts</button>
          </div>
          {project && !drafts.length && <p>No drafts on this page yet.</p>}
          <ul className="draft-list">{drafts.map(item => <li key={item.id}>
            <button className="secondary" disabled={busy} onClick={() => void action(async () => {
              setOpened(null); setOpened(await api<Draft>(`assessments/${item.id}`));
            })} aria-label={`Open ${item.intake.title}`}>{item.intake.title}</button>
          </li>)}</ul>
        </div>
      </div>
      {opened && <section className="draft-detail" aria-label="Saved draft detail">
        <h3>{opened.intake.title}</h3>
        <p>Saved draft · revision {opened.revision} · {new Date(opened.created_at).toLocaleString()}</p>
        <p>Starting point: {opened.intake.entry_point.replaceAll("_", " ")}</p>
        <p>Candidates: {opened.intake.candidates.join(", ")}</p>
        <ul>{opened.intake.requirements.map(item => <li key={item.id}>
          <strong>{item.id}</strong>: {item.statement} ({item.hard_constraint ? "hard constraint" : "preference"})
        </li>)}</ul>
        <p className="help">Read-only saved scope. No findings or recommendation have been generated.</p>
      </section>}
    </>}
    {busy && identity && <p role="status">Loading saved work…</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </section>;
}
