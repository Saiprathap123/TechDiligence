import { expect, test } from "@playwright/test";
import { readChat } from "../lib/chat-stream";

test("SSE reader handles split UTF-8, frames, and completed usage", async () => {
  const bytes = new TextEncoder().encode('data: {"type":"delta","text":"héllo"}\n\ndata: {"type":"completed","usage":{}}\n\n');
  const response = new Response(new ReadableStream({
    start(controller) { for (const byte of bytes) controller.enqueue(new Uint8Array([byte])); controller.close(); },
  }), { headers: { "Content-Type": "text/event-stream" } });
  const events: unknown[] = [];
  await readChat(response, event => events.push(event));
  expect(events).toEqual([{ type: "delta", text: "héllo" }, { type: "completed", usage: {} }]);
});

test("SSE reader rejects incomplete and malformed streams", async () => {
  for (const content of ['data: {"type":"delta","text":"partial"}\n\n', 'data: {"type":"delta","text":3}\n\n']) {
    const response = new Response(content, { headers: { "Content-Type": "text/event-stream" } });
    await expect(readChat(response, () => {})).rejects.toThrow();
  }
});
