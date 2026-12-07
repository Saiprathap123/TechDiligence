import type { EvidenceReport } from "../lib/chat-stream";

export default function EvidenceComparison({ report, accepted }: { report: EvidenceReport; accepted: boolean }) {
  const preferred = report.candidates.find(item => item.id === report.recommendation.preferred_vendor_id);
  return <section className="evidence-report" aria-labelledby="report-title">
    <h2 id="report-title">Evidence comparison</h2>
    {report.research_status === "incomplete" && <p role="status" className="error">
      Research incomplete. Source collection or verification could not establish a finished comparison. Read the run issues below.
    </p>}
    <p className="release-note">{accepted ? "Accepted by you." : "Draft for your review. No recommendation has been accepted."}
      {" "}Documentation findings are not production test results.</p>
    <h3>{preferred ? `Provisional choice: ${preferred.name}` : "No supported choice yet"}</h3>
    <p>{report.recommendation.rationale}</p>
    <p className="help">Scroll the comparison horizontally to inspect each candidate.</p>
    <div className="matrix-scroll" role="region" aria-label="Requirement comparison" tabIndex={0}>
      <table><caption>Every requirement is evaluated for each candidate.</caption>
        <thead><tr><th scope="col">Requirement</th>{report.candidates.map(item => <th scope="col" key={item.id}>{item.name}</th>)}</tr></thead>
        <tbody>{report.requirements.map(requirement => <tr key={requirement.id}>
          <th scope="row">{requirement.text}<span className="help requirement-kind">{requirement.kind}</span>
            {requirement.source_text && requirement.source_text !== requirement.text && <details>
              <summary>Original reviewed context</summary><p>{requirement.source_text}</p>
            </details>}
          </th>
          {report.candidates.map(candidate => {
            const finding = report.findings.find(item => item.vendor_id === candidate.id && item.requirement_id === requirement.id);
            return <td key={candidate.id}>{finding && <>
              <strong className={`verdict ${finding.verdict}`}>{finding.verdict}</strong>
              <p>{finding.claim}</p>
              <details><summary>Verification and evidence</summary>
                <p>{finding.verifier_reason}</p><p className="help">Verification: {finding.verification_status}. Evidence confidence: {finding.confidence}.</p>
                {finding.evidence_ids.map(id => {
                  const evidence = report.evidence.find(item => item.id === id);
                  if (!evidence) return null;
                  return <div className="source-excerpt" key={id}>
                    {evidence.source_url.startsWith("https://") && <a href={evidence.source_url} target="_blank" rel="noopener noreferrer">Open source</a>}
                    <blockquote>{evidence.supporting_excerpt}</blockquote>
                    <p className="help">{evidence.source_type} · Retrieved {evidence.retrieved_at}
                      <br />Published/updated: {evidence.source_published_at ?? "unknown"}</p>
                  </div>;
                })}
              </details>
            </>}</td>;
          })}
        </tr>)}</tbody>
      </table>
    </div>
    <details open={report.research_status === "incomplete"}><summary>Run issues, research limits and unresolved scope</summary>
      <ul>{report.limitations.map((item, index) => <li key={index}>{item}</li>)}</ul>
    </details>
    {!accepted && <p>Review the sources and unknowns, then send your acceptance or corrections in chat.</p>}
  </section>;
}
