const key = "techdiligence:sign-in-scope:v1";
const lifetime = 30 * 60 * 1000;
type Fields = { title: string; entry_point: string; candidates: string; requirements: string };

export function preserveScope(form: HTMLFormElement) {
  const data = new FormData(form);
  const fields = {
    title: String(data.get("title") ?? ""), entry_point: String(data.get("entry_point") ?? "comparison"),
    candidates: String(data.get("candidates") ?? ""), requirements: String(data.get("requirements") ?? ""),
  };
  if (!fields.title && !fields.candidates && !fields.requirements && fields.entry_point === "comparison") {
    try { sessionStorage.removeItem(key); } catch { /* No inputs need protecting. */ }
    return;
  }
  try {
    sessionStorage.setItem(key, JSON.stringify({ version: 1, saved_at: Date.now(), ...fields }));
  } catch {
    throw new Error("Could not preserve your scope in this tab. Copy your inputs somewhere safe before signing in.");
  }
}

export function takeScope(): Fields | null {
  try {
    const raw = sessionStorage.getItem(key);
    sessionStorage.removeItem(key);
    if (!raw || raw.length > 700000) return null;
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== "object") return null;
    const record = value as Record<string, unknown>;
    if (record.version !== 1 || typeof record.saved_at !== "number" ||
        !Number.isFinite(record.saved_at) || Date.now() - record.saved_at < 0 ||
        Date.now() - record.saved_at > lifetime ||
        typeof record.title !== "string" || record.title.length > 200 ||
        typeof record.entry_point !== "string" ||
        !["comparison", "new_application", "existing_stack"].includes(record.entry_point) ||
        typeof record.candidates !== "string" || record.candidates.length > 1100 ||
        typeof record.requirements !== "string" || record.requirements.length > 102000) return null;
    return { title: record.title, entry_point: record.entry_point,
      candidates: record.candidates, requirements: record.requirements };
  } catch { return null; }
}
