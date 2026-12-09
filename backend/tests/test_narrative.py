import asyncio
from types import SimpleNamespace

from vendor_intelligence.domain.contracts import CitedSegment
from vendor_intelligence.domain.narrative import has_citations, parse_segments
from vendor_intelligence.providers.bedrock import BedrockProvider

KEYS = ["a/r1", "b/r1"]
DOCS = [
    {
        "title": "Alpha: Self-hosting [met]",
        "blocks": ["Alpha can be self-hosted.", "Self-hosting is supported."],
    },
    {"title": "Beta: Self-hosting [unmet]", "blocks": ["Beta is cloud only."]},
]


def block(text, *citations):
    return {"text": text, "citations": list(citations)}


def cite(index, text):
    return {"document_index": index, "cited_text": text}


def test_a_citation_is_kept_only_if_it_quotes_a_block_we_supplied():
    segments = parse_segments(
        [
            block("Alpha can be self-hosted.", cite(0, "Alpha can be self-hosted.")),
            block(" It is documented ", cite(0, "Self-hosting   is supported.")),  # whitespace only
            block("and cheap.", cite(0, "Alpha is cheap.")),  # not something we supplied
            block(" Beta is out.", cite(5, "Beta is cloud only.")),  # no such document
            block(" Beta is cloud only.", cite(1, "Beta is cloud only.")),
        ],
        KEYS,
        DOCS,
    )
    assert [s.finding_refs for s in segments] == [["a/r1"], ["a/r1"], [], [], ["b/r1"]]
    assert segments[1].quotes == ["Self-hosting   is supported."]
    assert has_citations(segments)


def test_text_with_no_citation_is_kept_as_uncited_and_empty_runs_join_the_previous_text():
    segments = parse_segments(
        [block("Some framing."), block(" "), block("Cited.", cite(1, "Beta is cloud only."))],
        KEYS,
        DOCS,
    )
    assert segments[0].text == "Some framing. " and segments[0].finding_refs == []
    assert [s.finding_refs for s in segments] == [[], ["b/r1"]]
    assert not has_citations([CitedSegment(text="x")])


def test_bedrock_narrate_sends_citable_documents_without_structured_output():
    seen = {}

    class Client:
        messages = SimpleNamespace()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

    async def create(**kwargs):
        seen.update(kwargs)
        return SimpleNamespace(
            stop_reason="end_turn",
            content=[
                SimpleNamespace(
                    type="text",
                    text="Alpha can be self-hosted.",
                    citations=[
                        SimpleNamespace(
                            type="content_block_location",
                            document_index=0,
                            cited_text="Alpha can be self-hosted.",
                        ),
                        SimpleNamespace(
                            type="char_location", document_index=0, cited_text="ignored"
                        ),
                    ],
                ),
                SimpleNamespace(type="thinking", text="never returned"),
            ],
            usage=SimpleNamespace(input_tokens=10, output_tokens=5),
        )

    client = Client()
    client.messages.create = create
    provider = BedrockProvider("test-model", "us-east-1")
    provider._client = lambda: client  # type: ignore[method-assign]
    blocks, usage = asyncio.run(provider.narrate("SYSTEM", DOCS, "Explain."))
    content = seen["messages"][0]["content"]
    assert [item["type"] for item in content] == ["document", "document", "text"]
    assert content[0]["citations"] == {"enabled": True}
    assert content[0]["source"]["content"][1] == {
        "type": "text",
        "text": "Self-hosting is supported.",
    }
    assert (
        "output_config" in seen and "format" not in seen["output_config"]
    )  # citations and structured outputs conflict
    assert "temperature" not in seen
    assert blocks == [
        {
            "text": "Alpha can be self-hosted.",
            "citations": [{"document_index": 0, "cited_text": "Alpha can be self-hosted."}],
        }
    ]
    assert usage == {"input_tokens": 10, "output_tokens": 5}
