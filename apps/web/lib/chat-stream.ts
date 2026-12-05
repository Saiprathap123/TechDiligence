export type Message = { role: "user" | "assistant"; content: string };
export type ChatEvent = { type: "started"; run_id: string; conversation_id: string | null } |
  { type: "stage"; message: string } | { type: "delta"; text: string } |
  { type: "usage"; usage: Record<string, number> } | { type: "completed"; usage: Record<string, number> } |
  { type: "error"; code: string; message: string };

function parseEvent(raw: string): ChatEvent {
  const value = JSON.parse(raw);
  if (!value || typeof value !== "object") throw new Error("Invalid stream response");
  const valid = value.type === "started" ? typeof value.run_id === "string" &&
    (value.conversation_id === null || typeof value.conversation_id === "string") :
    value.type === "stage" || value.type === "error" ? typeof value.message === "string" :
    value.type === "delta" ? typeof value.text === "string" :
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
      if (buffer.length > 20000) throw new Error("Stream event is too large");
      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        if (!frame.startsWith("data: ")) continue;
        const event = parseEvent(frame.slice(6));
        onEvent(event);
        if (event.type === "error") throw new Error(event.message);
        if (event.type === "completed") finished = true;
      }
      if (chunk.done) break;
    }
    if (!finished) throw new Error("Connection ended before the response completed");
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
