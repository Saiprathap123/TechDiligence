"""Spike: can LangChain's Bedrock wrapper drive Claude Sonnet 5.5 the way our adapter does?"""
import os
from langchain_aws import ChatAnthropicBedrock
from langchain_core.tools import tool

region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")

@tool
def search_web(queries: list[str]) -> str:
    """Search the vendor's official sources."""
    return "ok"

def attempt(label, **kwargs):
    try:
        model = ChatAnthropicBedrock(model="global.anthropic.claude-sonnet-5-5", region_name=region, max_tokens=2000, **kwargs)
        reply = model.bind_tools([search_web]).invoke("Find Langfuse self-hosting docs. Use the tool.")
        calls = [(c["name"], c["args"]) for c in reply.tool_calls]
        print(f"OK   {label}: tool_calls={calls} usage={reply.usage_metadata}")
    except Exception as error:
        print(f"FAIL {label}: {type(error).__name__}: {str(error)[:260]}")

attempt("defaults (no thinking/effort args)")
attempt("between_tools + effort=medium via output_config",
        thinking={"type": "between_tools"}, output_config={"effort": "medium"})
