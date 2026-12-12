"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { describeAnswer, readChat, type Answer, type EvidenceReport, type Intake, type Message,
  type Question } from "../lib/chat-stream";
import EvidenceComparison from "./evidence-report";
import QuestionCard from "./question-card";

type Props = {
  signedIn: boolean; conversationId: string | null; onRunning: (busy: boolean) => void;
  onStored: () => void;
};

// An answer about the report ends with [n] markers; they point at the report's numbered sources.
function withSources(text: string, count: number) {
  return text.split(/(\[\d+\])/g).map((part, index) => {
    const n = /^\[(\d+)\]$/.exec(part)?.[1];
    return n && +n >= 1 && +n <= count
      ? <a key={index} href={`#cite-${n}`} className="cite" aria-label={`Source ${n}`}>{part}</a>
      : part;
  });
}

export default function ChatConversation({ signedIn, conversationId, onRunning, onStored }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [partial, setPartial] = useState("");
  const [stage, setStage] = useState("Ready");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(Boolean(conversationId));
  const [error, setError] = useState("");
  const [intake, setIntake] = useState<Intake | null>(null);
  const [report, setReport] = useState<EvidenceReport | null>(null);
  const [progress, setProgress] = useState<string[]>([]);
  const [resumable, setResumable] = useState(false);
  const [questions, setQuestions] = useState<Question[]>([]);
  const stateToken = useRef<string | null>(null);
  const active = useRef<AbortController | null>(null);
  const currentId = useRef(conversationId);
  const completeHistory = useRef<Message[]>([]);
  const composer = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    if (conversationId) {
      fetch(`/api/chat/conversations/${conversationId}`, { cache: "no-store", signal: controller.signal })
        .then(async response => {
          if (!response.ok) throw new Error("Conversation could not load. Please select it again.");
          const result = await response.json();
          setMessages(result.messages);
          completeHistory.current = result.messages;
          setIntake(result.intake ?? null);
          setReport(result.report ?? null);
          setResumable(Boolean(result.resumable));
          setQuestions(result.pending_questions ?? []);
          if (["failed", "cancelled", "running"].includes(result.last_run_status)) {
            setStage(`Previous response: ${result.last_run_status}`);
            setError(result.resumable
              ? "The previous response did not finish. Resume it to continue from where it stopped, or send a new message."
              : "The previous response did not finish. You can send a new message or start a new chat.");
          }
        }).catch(error => { if (!controller.signal.aborted) setError(error.message); })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }
    return () => { controller.abort(); active.current?.abort(); };
  }, [conversationId]);

  async function send(event: FormEvent) {
    event.preventDefault();
    if (active.current || !input.trim() || loading) return;
    const text = input.trim();
    setInput("");
    await execute(signal => fetch("/api/chat/stream", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal,
      body: JSON.stringify({ request_id: crypto.randomUUID(), message: text,
        ...(signedIn ? { conversation_id: currentId.current } : {
          history: completeHistory.current, state_token: stateToken.current,
          // The signed state names the report; the server accepts this copy only if it matches.
          ...(report && intake?.report_id === report.id ? { report } : {}),
        }) }),
    }), text);
  }

  // Continue an interrupted response from its last saved step. Nothing new is sent.
  async function resume() {
    if (active.current || loading || !currentId.current) return;
    await execute(signal => fetch(`/api/chat/conversations/${currentId.current}/resume`, {
      method: "POST", headers: { "Content-Type": "application/json" }, signal,
      body: JSON.stringify({ request_id: crypto.randomUUID() }),
    }));
  }

  // Continue a paused run with the answers. The same run carries on from where it stopped.
  async function answerQuestions(answers: Record<string, Answer>) {
    if (active.current || loading || !currentId.current) return;
    const asked = questions;
    const shown = asked.map(item => `${item.header}: ${describeAnswer(answers[item.id])}`).join("\n");
    await execute(signal => fetch(`/api/chat/conversations/${currentId.current}/answer`, {
      method: "POST", headers: { "Content-Type": "application/json" }, signal,
      body: JSON.stringify({ request_id: crypto.randomUUID(), answers }),
    }), undefined, { shown, asked });
  }

  // Runs one streamed response. `text` is the message just sent; a resume has none, and an
  // answer to a question shows the answers instead (`reply`).
  async function execute(start: (signal: AbortSignal) => Promise<Response>, text?: string,
    reply?: { shown: string; asked: Question[] }) {
    const controller = new AbortController();
    active.current = controller;
    const deadline = setTimeout(() => controller.abort("timeout"), 3_700_000);
    const previous = completeHistory.current;
    const resuming = text === undefined;
    let answer = "";
    let completed = false;
    let accepted = false;
    let nextIntake: Intake | null = null;
    let nextToken: string | null = null;
    let nextReport: EvidenceReport | null = null;
    let researchIncomplete = false;
    let nextQuestions: Question[] = [];
    if (text !== undefined) setMessages(items => [...items, { role: "user", content: text }]);
    if (reply) { setMessages(items => [...items, { role: "user", content: reply.shown }]); setQuestions([]); }
    setPartial(""); setError(""); setBusy(true);
    onRunning(true);
    setStage("Connecting");
    setProgress([]);
    try {
      const response = await start(controller.signal);
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.detail ?? "Chat could not start. Please try later.");
      }
      await readChat(response, event => {
        if (event.type === "started") { currentId.current = event.conversation_id; accepted = true; }
        if (event.type === "stage") {
          setStage(event.message);
          setProgress(items => [...items.slice(-29), event.message]);
        }
        if (event.type === "delta") { answer += event.text; setPartial(answer); }
        if (event.type === "question") nextQuestions = event.questions;
        if (event.type === "completed") {
          completed = true; nextIntake = event.intake ?? null; nextToken = event.state_token ?? null;
          nextReport = event.report ?? null;
          researchIncomplete = event.report?.research_status === "incomplete";
        }
      });
      if (!completed) throw new Error("Response did not complete");
      completeHistory.current = reply ? [...previous, { role: "user", content: reply.shown }, { role: "assistant", content: answer }]
        : resuming ? [...previous, { role: "assistant", content: answer }]
        : [...previous, { role: "user", content: text }, { role: "assistant", content: answer }];
      setResumable(false);
      setQuestions(nextQuestions);
      setMessages(items => [...items, { role: "assistant", content: answer }]);
      setIntake(nextIntake); stateToken.current = nextToken;
      if (nextReport) setReport(nextReport);
      setPartial("");
      setStage(nextQuestions.length ? "Waiting for your answer" : researchIncomplete ? "Research incomplete" : "Response complete");
    } catch (error) {
      if (text !== undefined) {
        setInput(text);
        if (!accepted) setMessages(items => items.slice(0, -1));
      }
      if (reply) {
        // The server keeps the question open until an answer completes, so show it again.
        setMessages(items => items.slice(0, -1));
        setQuestions(reply.asked);
      }
      setStage(controller.signal.aborted ? "Response stopped" : "Response failed");
      const failure = error instanceof Error ? error.message : "The response was interrupted";
      if (resuming && failure.includes("no interrupted")) setResumable(false);
      if (reply && failure.includes("No question is waiting")) setQuestions([]);
      setError(controller.signal.aborted ? "This response is incomplete. You can send another message or start a new chat." :
        failure);
    } finally {
      clearTimeout(deadline); active.current = null;
      setBusy(false); onRunning(false);
      if (signedIn) onStored();
      composer.current?.focus();
    }
  }

  return <section className="conversation" aria-labelledby="chat-title">
    <div className="conversation-heading">
      <p className="eyebrow">Your technical decision</p>
      <h1 id="chat-title">What are you building or improving?</h1>
      <p>Describe your idea, current stack, or technologies to compare. We’ll clarify what matters.</p>
      <p className="release-note">Confirm your requirements to start bounded public-source research, verification, and comparison. Search keywords go to Exa; the configured model provider (Claude on Amazon Bedrock, or Groq) reads the sources. Do not share confidential information.</p>
    </div>
    <div className="transcript" aria-label="Conversation messages" role="region">
      {!messages.length && !loading && <p className="empty-chat">For example: “I’m building a RAG application. Compare vector databases for 10 million vectors, with Python support and a $100 monthly budget.”</p>}
      {loading && <p role="status">Loading conversation…</p>}
      {messages.map((message, index) => <article className={`message ${message.role}`} key={index}>
        <h2>{message.role === "user" ? "You" : "TechDiligence"}</h2><p>{message.role === "assistant" ? withSources(message.content, report?.citations?.length ?? 0) : message.content}</p>
      </article>)}
      {partial && <article className="message assistant partial"><h2>TechDiligence · {busy ? "responding" : "incomplete"}</h2><p>{partial}</p></article>}
    </div>
    <div className="execution-status" role="status" aria-label="Agent status" aria-live="polite">{stage}</div>
    {progress.length > 0 && <details className="agent-progress"><summary>Agent activity ({progress.length} steps)</summary>
      <ol>{progress.map((item, index) => <li key={index}>{item}</li>)}</ol>
    </details>}
    {intake && <p className="release-note" role="status" aria-label="Assessment state">
      {intake.phase === "awaiting_confirmation" ? "Understanding ready for your review. Confirm it or send corrections." :
        intake.phase === "completed" ? "Comparison accepted for this reviewed version." :
        intake.phase === "report_review" ? "Requirements confirmed. Comparison ready for your review." :
        "Requirements confirmed. Research is pending."}
    </p>}
    {report && intake?.report_id === report.id && <EvidenceComparison report={report} accepted={intake.phase === "completed"} />}
    {questions.length > 0 && !busy && <QuestionCard key={questions.map(item => item.id).join()}
      questions={questions} busy={busy} onSubmit={answerQuestions} />}
    {error && <p role="alert" aria-label="Chat error" className="error">{error}</p>}
    {resumable && !busy && <p className="resume-banner">
      <button type="button" onClick={resume}>Resume where it stopped</button>
      <span className="help"> Finished research is kept; only the unfinished step runs again.</span>
    </p>}
    <form className="composer" onSubmit={send}>
      <label htmlFor="message">Message</label>
      <textarea id="message" ref={composer} value={input} onChange={event => setInput(event.target.value)}
        rows={4} required disabled={busy || loading || questions.length > 0}
        placeholder={questions.length ? "Answer the question above to continue…" : "Tell us about your requirements and constraints…"} aria-describedby="chat-privacy" />
      <div className="composer-actions">
        <span id="chat-privacy" className="help">{signedIn ? "History is saved automatically to your account." : "Temporary guest chat. No saved history."} Review the agent’s understanding before an assessment. Do not share secrets.</span>
        {busy ? <button key="stop" type="button" className="secondary" onClick={event => {
          event.preventDefault(); active.current?.abort();
        }}>Stop response</button> :
          <button key="send" disabled={loading || !input.trim() || questions.length > 0} type="submit">Send message</button>}
      </div>
    </form>
  </section>;
}
