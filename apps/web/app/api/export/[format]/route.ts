import { json, privateHeaders, sameOrigin } from "../../../../lib/server-auth";

export const runtime = "nodejs";
const FORMATS = new Set(["pdf", "xlsx", "docx"]);

// Stateless: the browser posts the report it already holds; the backend validates and renders it.
export async function POST(request: Request, context: { params: Promise<{ format: string }> }) {
  const headers = privateHeaders();
  const format = (await context.params).format;
  if (!FORMATS.has(format)) return json({ detail: "Not found" }, headers, 404);
  if (!sameOrigin(request)) return json({ detail: "Origin rejected" }, headers, 403);
  if (request.headers.get("content-type")?.split(";")[0].trim() !== "application/json") {
    return json({ detail: "JSON required" }, headers, 415);
  }
  const reader = request.body?.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  if (reader) {
    while (true) {
      const part = await reader.read();
      if (part.done) break;
      size += part.value.byteLength;
      if (size > 4 * 1024 * 1024) {
        await reader.cancel();
        return json({ detail: "Request too large" }, headers, 413);
      }
      chunks.push(part.value);
    }
  }
  const body = Buffer.concat(chunks).toString("utf8");
  try { JSON.parse(body); } catch { return json({ detail: "Invalid JSON" }, headers, 400); }
  const target = new URL(`/api/v1/reports/export/${format}`, process.env.INTERNAL_API_ORIGIN ?? "http://127.0.0.1:8000");
  const upstream = await fetch(target, {
    method: "POST", headers: { "Content-Type": "application/json" }, body, cache: "no-store", redirect: "error",
    signal: AbortSignal.any([request.signal, AbortSignal.timeout(60_000)]),
  }).catch(() => null);
  if (!upstream || !upstream.ok) {
    return json({ detail: "The file could not be created." }, headers, upstream?.status === 422 ? 422 : 503);
  }
  headers.set("Content-Type", upstream.headers.get("content-type") ?? "application/octet-stream");
  headers.set("Content-Disposition", upstream.headers.get("content-disposition") ?? `attachment; filename="report.${format}"`);
  headers.set("X-Content-Type-Options", "nosniff");
  return new Response(await upstream.arrayBuffer(), { status: 200, headers });
}
