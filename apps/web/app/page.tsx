"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import ChatConversation from "./chat-conversation";

type Identity = { available: boolean; signed_in: boolean; email?: string };
type HistoryItem = { id: string; title: string };

export default function Home() {
  const [identity, setIdentity] = useState<Identity | null>(null);
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [accountBusy, setAccountBusy] = useState(false);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/auth/session", { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error();
        setIdentity(await response.json());
      }).catch(() => { if (!controller.signal.aborted) setError("Sign-in status is unavailable. Please reload to try again."); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!identity?.signed_in) return;
    const controller = new AbortController();
    fetch(`/api/chat/conversations?limit=20&offset=${offset}`, { cache: "no-store", signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error();
        setItems((await response.json()).items);
      }).catch(() => { if (!controller.signal.aborted) setError("Conversation history could not load. Please try again."); });
    return () => controller.abort();
  }, [identity?.signed_in, refresh, offset]);

  async function account(action: "sign-in" | "sign-out") {
    setAccountBusy(true);
    setError("");
    try {
      const response = await fetch(`/auth/${action}`, { method: "POST" });
      if (!response.ok) throw new Error("Sign-in service is unavailable. Please try again.");
      if (action === "sign-in") window.location.assign((await response.json()).url);
      else {
        setItems([]); setSelected(null); setOffset(0);
        setRevision(value => value + 1);
        setIdentity({ available: true, signed_in: false });
      }
    } catch (error) {
      setError(error instanceof Error ? error.message : "Account request failed");
    } finally { setAccountBusy(false); }
  }

  const disabled = running || accountBusy;
  return <main>
    <header>
      <Link className="brand" href="/">TechDiligence</Link>
      <div className="account-row">
        {identity?.signed_in ? <>
          <span className="account-email">Signed in as {identity.email}</span>
          <button className="secondary" disabled={disabled} onClick={() => void account("sign-out")}>Sign out</button>
        </> : <button className="secondary" disabled={disabled || !identity?.available}
          onClick={() => void account("sign-in")}>Sign in with GitHub</button>}
      </div>
    </header>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="chat-layout">
      <aside aria-label="Conversations" className="history-panel">
        <button disabled={disabled} onClick={() => { setSelected(null); setRevision(value => value + 1); }}>New chat</button>
        <h2>Recent conversations</h2>
        {identity?.signed_in ? <>
          <p className="help">Your conversations and activity are stored automatically.</p>
          <ul className="history-list">{items.map(item => <li key={item.id}>
            <button className="history-item" disabled={disabled} aria-current={selected === item.id ? "true" : undefined}
              onClick={() => { setSelected(item.id); setRevision(value => value + 1); }}>{item.title}</button>
          </li>)}</ul>
          {!items.length && <p className="help">No conversations on this page.</p>}
          <div className="actions">
            <button className="secondary" disabled={disabled || offset === 0} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous</button>
            <button className="secondary" disabled={disabled || items.length < 20} onClick={() => setOffset(value => value + 20)}>Next</button>
          </div>
        </> : <p className="help">Sign-in is optional. Guest chats disappear when you leave or reload. They are not stored in our database or tracing system.</p>}
      </aside>
      {identity ? <ChatConversation key={`${identity.signed_in ? "signed" : "guest"}-${selected ?? "new"}-${revision}`}
        signedIn={Boolean(identity?.signed_in)} conversationId={selected} onRunning={setRunning}
        onStored={() => { setOffset(0); setRefresh(value => value + 1); }} /> :
        <section className="conversation"><p role="status">Checking sign-in status…</p></section>}
    </div>
    <footer>Evidence before conclusions. Missing evidence stays unknown.</footer>
  </main>;
}
