# --- standard library ---
import asyncio
import json
import os
import urllib.parse
import urllib.request
from contextvars import ContextVar
from functools import lru_cache

# --- third-party ---
import boto3
from bedrock_agentcore.identity import requires_access_token
from bedrock_agentcore.runtime import BedrockAgentCoreApp
from memory.session import get_memory_session_manager

# --- this project ---
from model.load import load_model
from parse import (
    Unauthenticated,
    actor_id_from_headers,
    bearer_token_from_headers,
    parse_payload,
)
from strands import Agent, tool
from strands.agent.conversation_manager.null_conversation_manager import (
    NullConversationManager,
)

# --- configuration ---
DEFAULT_SYSTEM_PROMPT = "You are a helpful assistant. Use tools when appropriate."
AWS_REGION = os.environ.get("AWS_REGION", "us-east-2")
GUARDRAIL_ID = os.environ["GUARDRAIL_ID"]
GUARDRAIL_VERSION = os.environ["GUARDRAIL_VERSION"]
_bedrock_runtime = boto3.client("bedrock-runtime", region_name=AWS_REGION)

# Define a collection of tools used by the model
tools = []


# Define a simple function tool
@tool
def add_numbers(a: int, b: int) -> int:
    """Return the sum of two numbers"""
    return a + b


tools.append(add_numbers)


@tool
def word_count(text: str) -> int:
    """Count the number of words in the given text."""
    return len(text.split())


tools.append(word_count)

# Case API (OAuth-protected): AgentCore Identity swaps the workload identity for an M2M token
CASE_API_URL = os.environ.get("CASE_API_URL")
CASE_API_PROVIDER = os.environ.get(
    "CREDENTIAL_CASE_API_M2M_NAME", "ToshAssistant_default_case-api-m2m"
)

# The verified caller's own token, set per request in invoke; the model never sees it
_user_token: ContextVar[str] = ContextVar("user_token", default="")


def _http_get_json(url: str, headers: dict) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


@requires_access_token(
    provider_name=CASE_API_PROVIDER, scopes=["case-api/read"], auth_flow="M2M"
)
async def _fetch_case(case_id: str, *, access_token: str) -> dict:
    url = f"{CASE_API_URL}/cases/{urllib.parse.quote(case_id, safe='')}"
    headers = {
        "Authorization": f"Bearer {access_token}",  # the agent (M2M)
        "X-User-Token": _user_token.get(),  # the user and their company
    }
    return await asyncio.to_thread(_http_get_json, url, headers)


# Kept separate from _fetch_case so access_token never appears in the tool's input schema
@tool
async def get_case_status_api(case_id: str) -> dict:
    """Look up a case's current status from the Case API by case ID."""
    return await _fetch_case(case_id)


if CASE_API_URL:
    tools.append(get_case_status_api)


def _make_conversation_manager():
    return NullConversationManager()


def _tool_results_since(messages, start):
    """Text of every tool result added to the conversation during this request."""
    sources = []
    for message in messages[start:]:
        for block in message.get("content", []):
            tool_result = block.get("toolResult")
            if not tool_result:
                continue
            for item in tool_result.get("content", []):
                if "text" in item:
                    sources.append(item["text"])
                elif "json" in item:
                    sources.append(json.dumps(item["json"]))
    return sources


def _final_answer(messages):
    """Text of the agent's last message."""
    for message in reversed(messages):
        if message.get("role") == "assistant":
            return "".join(b["text"] for b in message.get("content", []) if "text" in b)
    return ""


def _apply_grounding_check(sources, query, answer):
    """Return (text to send, whether the guardrail intervened, grounding scores)."""
    if not sources:
        return answer, False, None  # nothing to ground against
    content = [
        {"text": {"text": s, "qualifiers": ["grounding_source"]}} for s in sources
    ]
    content.append({"text": {"text": query, "qualifiers": ["query"]}})
    content.append({"text": {"text": answer, "qualifiers": ["guard_content"]}})
    result = _bedrock_runtime.apply_guardrail(
        guardrailIdentifier=GUARDRAIL_ID,
        guardrailVersion=GUARDRAIL_VERSION,
        source="OUTPUT",
        content=content,
    )
    scores = {
        f["type"]: f["score"]
        for a in result.get("assessments", [])
        for f in a.get("contextualGroundingPolicy", {}).get("filters", [])
    }
    if result["action"] == "GUARDRAIL_INTERVENED":
        outputs = result.get("outputs") or [{"text": "I can't provide that answer."}]
        return outputs[0]["text"], True, scores
    return answer, False, scores


@lru_cache(maxsize=128)
def _get_agent(session_id: str, actor_id: str) -> Agent:
    """Given a session_id and actor_id, return or construct the corresponding Strands agent.
    Note: caching helps avoid repeated identity fetches on non-bedrock model loads
    and supports in-memory session management for local dev."""
    return Agent(
        model=load_model(),
        session_manager=get_memory_session_manager(session_id, actor_id),
        conversation_manager=_make_conversation_manager(),
        system_prompt=DEFAULT_SYSTEM_PROMPT,
        tools=tools,
    )


def create_app():
    app = BedrockAgentCoreApp()
    log = app.logger

    @app.entrypoint
    async def invoke(payload, context):
        log.info("Invoking Agent.....")

        headers = getattr(context, "request_headers", None) or {}
        session_id = getattr(context, "session_id", None) or "default-session"

        try:
            actor_id = actor_id_from_headers(headers)
        except Unauthenticated as exc:
            log.warning(f"Rejected request: {exc}")  # the reason only, never the token
            yield {"response": "Not authorized.", "guardrailIntervened": False}
            return

        _user_token.set(bearer_token_from_headers(headers))
        prompt = parse_payload(payload)

        log.info(f"Invoking with session_id={session_id} and actor_id={actor_id}")
        agent = _get_agent(session_id, actor_id)

        start = len(agent.messages)
        async for _ in agent.stream_async(prompt):
            pass

        answer = _final_answer(agent.messages)
        sources = _tool_results_since(agent.messages, start)
        query = prompt if isinstance(prompt, str) else ""
        text, intervened, scores = _apply_grounding_check(sources, query, answer)
        log.info(
            f"Grounding check: sources={len(sources)} scores={scores} intervened={intervened}"
        )
        if intervened:
            log.warning(f"Guardrail intervened on answer: {answer!r}")
        yield {"response": text, "guardrailIntervened": intervened}

    return app


app = create_app()
if __name__ == "__main__":
    app.run()
