"""Grounded prose: build the documents a model may cite, and check what it cites.

Native citations (the API's own document citations) return, for each sentence, which supplied
document and which exact block it rests on. Each verified finding is supplied as one document:
its claim is block 0 and each retrieved excerpt is a further block, so a citation's text is
either the claim or an exact excerpt. This module never calls a model; it only prepares those
documents and keeps a citation only if it points at something we really supplied.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from vendor_intelligence.domain.contracts import (
    Candidate,
    CitedSegment,
    Evidence,
    Finding,
    Requirement,
)
from vendor_intelligence.domain.report import reference


def squash(text: str) -> str:
    return " ".join(text.split())


def finding_documents(
    refs: Sequence[str],
    findings: Sequence[Finding],
    evidence: Sequence[Evidence],
    candidates: Sequence[Candidate],
    requirements: Sequence[Requirement],
) -> tuple[list[dict[str, Any]], list[str]]:
    """One document per cited finding. Returns the documents and their finding keys, in order."""
    by_key = {reference(item): item for item in findings}
    names = {item.id: item.name for item in candidates}
    needs = {item.id: item.text for item in requirements}
    documents: list[dict[str, Any]] = []
    keys: list[str] = []
    for key in dict.fromkeys(refs):
        finding = by_key.get(key)
        if finding is None:
            continue
        excerpts = [
            item.supporting_excerpt
            for item in evidence
            if item.vendor_id == finding.vendor_id and item.id in finding.evidence_ids
        ]
        title = (
            f"{names.get(finding.vendor_id, finding.vendor_id)}: "
            f"{needs.get(finding.requirement_id, finding.requirement_id)} [{finding.verdict}]"
        )
        documents.append({"title": title, "blocks": [finding.claim, *excerpts]})
        keys.append(key)
    return documents, keys


def parse_segments(
    blocks: Sequence[Mapping[str, Any]],
    keys: Sequence[str],
    documents: Sequence[Mapping[str, Any]],
) -> list[CitedSegment]:
    """Turn the model's cited text into segments. A citation survives only if its document
    exists and its cited text is exactly one of the blocks we supplied for that document."""
    segments: list[CitedSegment] = []
    for block in blocks:
        text = str(block.get("text", ""))
        if not text.strip():
            if segments and text:
                segments[-1] = segments[-1].model_copy(update={"text": segments[-1].text + text})
            continue
        refs: list[str] = []
        quotes: list[str] = []
        for citation in block.get("citations", []) or []:
            index = citation.get("document_index")
            cited = str(citation.get("cited_text", ""))
            if not isinstance(index, int) or not 0 <= index < len(keys):
                continue
            supplied = {squash(item) for item in documents[index]["blocks"]}
            if squash(cited) in supplied:
                refs.append(keys[index])
                quotes.append(cited)
        segments.append(
            CitedSegment(
                text=text,
                finding_refs=list(dict.fromkeys(refs)),
                quotes=list(dict.fromkeys(quotes)),
            )
        )
    return segments


def has_citations(segments: Sequence[CitedSegment]) -> bool:
    return any(item.finding_refs for item in segments)
