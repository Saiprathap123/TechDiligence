export type Message = { role: "user" | "assistant"; content: string };
export type Intake = { brief_id: string; report_id?: string | null;
  phase: "awaiting_confirmation" | "execution_blocked" | "research_ready" | "report_review" | "completed" };
export type Citation = { evidence_id: string; vendor_id: string; url: string; link: string;
  excerpt: string; source_type: string; retrieved_at: string };
export type ReportPoint = { text: string; finding_refs: string[] };
export type EvidenceReport = {
  research_status?: "complete" | "incomplete";
  id: string; brief_id: string; review_status: "pending" | "accepted";
  candidates: { id: string; name: string }[];
  requirements: { id: string; text: string; kind: string; source_text?: string | null }[];
  evidence: { id: string; source_url: string; source_type: string; supporting_excerpt: string;
    retrieved_at: string; source_published_at: string | null; content_hash: string }[];
  findings: { vendor_id: string; requirement_id: string; claim: string;
    verdict: "met" | "unmet" | "unknown" | "conflicting"; evidence_ids: string[];
    verification_status: string; verifier_reason: string; confidence: string }[];
  recommendation: { preferred_vendor_id: string | null; rationale: string; finding_refs: string[];
    tradeoffs?: ReportPoint[]; risks?: ReportPoint[]; would_change?: ReportPoint[] };
  decision?: "recommend" | "conditional" | "abstain";
  conditions?: string[];
  unknowns?: { vendor_id: string; requirement_id: string; verdict: "unknown" | "conflicting"; reason: string }[];
  citations?: Citation[];
  changes?: string[];
  rationale_segments?: { text: string; finding_refs: string[]; quotes: string[] }[];
  sources?: { url: string; vendor_id: string; source_type: string; retrieved_at: string; evidence_ids: string[] }[];
  limitations: string[];
  context?: string[];
  budget_cap_usd?: number | null;
  cost_estimates?: { vendor_id: string; plan: string;
    status: "computed" | "needs_input" | "custom_quote" | "over_plan_limit";
    monthly_usd: number | null; is_lower_bound: boolean; fits_budget: "yes" | "no" | "unknown";
    assumptions: string[]; evidence_ids: string[] }[];
};
export type QuestionOption = { label: string; description: string };
export type Question = {
  id: string; kind: "plan" | "scope" | "identity" | "cost" | "follow_up"; header: string;
  question: string; why: string; options: QuestionOption[]; multiple: boolean; default: string[];
  skip_effect: string; candidate_id: string | null; requirement_ids: string[];
};
export type Answer = { selected: string[]; text: string; skipped: boolean };
export type ChatEvent = { type: "started"; run_id: string; conversation_id: string | null } |
  { type: "stage"; message: string } | { type: "delta"; text: string } |
  { type: "usage"; usage: Record<string, number> } | { type: "question"; questions: Question[] } |
  { type: "completed"; usage: Record<string, number>; awaiting_input?: boolean;
    intake?: Intake | null; state_token?: string | null; report?: EvidenceReport | null } |
  { type: "error"; code: string; message: string };

function parseEvent(raw: string): ChatEvent {
  const value = JSON.parse(raw);
  if (!value || typeof value !== "object") throw new Error("Invalid stream response");
  const valid = value.type === "started" ? typeof value.run_id === "string" &&
    (value.conversation_id === null || typeof value.conversation_id === "string") :
    value.type === "stage" || value.type === "error" ? typeof value.message === "string" :
    value.type === "delta" ? typeof value.text === "string" :
    value.type === "question" ? Array.isArray(value.questions) &&
      value.questions.every((item: unknown) => !!item && typeof (item as Question).id === "string" &&
        typeof (item as Question).question === "string" && Array.isArray((item as Question).options)) :
    value.type === "usage" || value.type === "completed" ? value.usage && typeof value.usage === "object" : false;
  if (!valid) throw new Error("Invalid stream response");
  return value as ChatEvent;
}

export async function readChat(response: Response, onEvent: (event: ChatEvent) => void) {
  if (!response.body || !response.headers.get("content-type")?.startsWith("text/event-stream")) {
    throw new Error("Chat returned an invalid response");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;
  try {
    while (true) {
      const chunk = await reader.read();
      buffer += decoder.decode(chunk.value, { stream: !chunk.done });
      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        if (boundary > 200000) throw new Error("Stream event is too large");
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (!frame.startsWith("data: ")) continue;
        const event = parseEvent(frame.slice(6));
        onEvent(event);
        if (event.type === "error") throw new Error(event.message);
        if (event.type === "completed") finished = true;
      }
      if (buffer.length > 200000) throw new Error("Stream event is too large");
      if (chunk.done) break;
    }
    if (!finished) throw new Error("Connection ended before the response completed");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

// What a person's answer reads as in the transcript. The server writes the same line from the
// questions it asked, so what is shown now matches what is shown after a reload.
export function describeAnswer(answer: Answer) {
  const parts = [...answer.selected, answer.text.trim()].filter(Boolean);
  return answer.skipped || !parts.length ? "skipped" : parts.join("; ");
}
