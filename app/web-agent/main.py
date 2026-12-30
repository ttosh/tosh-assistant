# --- standard library ---
import json
import os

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
    parse_payload,
)
from strands import Agent
from strands.agent.conversation_manager.null_conversation_manager import (
    NullConversationManager,
)
from strands.tools.mcp import MCPClient

# --- configuration ---
DEFAULT_SYSTEM_PROMPT = (
    "You help users check the status of support cases. "
    "For any question about a case, always call the case lookup tool; never answer from earlier conversation. "
    "Report only what the tool returns. "
    "If the tool finds no result, say only that no result was found for that case; don't guess why."
)
AWS_REGION = os.environ.get("AWS_REGION", "us-east-2")
GUARDRAIL_ID = os.environ["GUARDRAIL_ID"]
GUARDRAIL_VERSION = os.environ["GUARDRAIL_VERSION"]
_bedrock_runtime = boto3.client("bedrock-runtime", region_name=AWS_REGION)

GATEWAY_URL = os.environ["GATEWAY_URL"]
EXCHANGE_PROVIDER = os.environ["EXCHANGE_PROVIDER"]

BLOCKING_POLICIES = ("contentPolicy", "topicPolicy", "wordPolicy")

@requires_access_token(
    provider_name=EXCHANGE_PROVIDER,
    scopes=[],
    auth_flow="ON_BEHALF_OF_TOKEN_EXCHANGE",
    custom_parameters={"subject_token_type": "urn:ietf:params:oauth:token-type:access_token"},
)
async def _gateway_token(*, access_token: str) -> str:
    return access_token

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

def _make_conversation_manager():
    return NullConversationManager()

def _final_answer(messages):
    """Text of the agent's last message."""
    for message in reversed(messages):
        if message.get("role") == "assistant":
            return "".join(b["text"] for b in message.get("content", []) if "text" in b)
    return ""


def _prompt_text(prompt):
    if isinstance(prompt, str):
        return prompt
    last = prompt[-1] if prompt else {}
    return " ".join(b["text"] for b in last.get("content", []) if "text" in b)


def _check_input(text):
    """Return a refusal message if the input is blocked, else None. PII masking alone doesn't block."""
    result = _bedrock_runtime.apply_guardrail(
        guardrailIdentifier=GUARDRAIL_ID,
        guardrailVersion=GUARDRAIL_VERSION,
        source="INPUT",
        content=[{"text": {"text": text}}],
    )
    assessments = result.get("assessments", [])
    if any(p in a for a in assessments for p in BLOCKING_POLICIES):
        return (result.get("outputs") or [{"text": "I can't help with that request."}])[0]["text"]
    return None


def _check_output(sources, query, answer):
    """Return (text to send, whether the guardrail changed it, grounding scores)."""
    content = []
    if sources:
        content = [{"text": {"text": s, "qualifiers": ["grounding_source"]}} for s in sources]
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
        return outputs[-1]["text"], True, scores
    return answer, False, scores


def _build_agent(session_manager, gateway: MCPClient) -> Agent:
    return Agent(
        model=load_model(),
        session_manager=session_manager,
        conversation_manager=_make_conversation_manager(),
        system_prompt=DEFAULT_SYSTEM_PROMPT,
        tools=[gateway],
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
        
        try:
            prompt = parse_payload(payload)
        except (TypeError, ValueError):
            yield {"response": "Bad request.", "guardrailIntervened": False}
            return
        
        refusal = _check_input(_prompt_text(prompt))
        if refusal:
            log.warning("Input blocked by guardrail")
            yield {"response": refusal, "guardrailIntervened": True}
            return

        log.info(f"Invoking with session_id={session_id} and actor_id={actor_id}")
        token = await _gateway_token()
        gateway = MCPClient(url=GATEWAY_URL, headers={"Authorization": f"Bearer {token}"})
        session_manager = get_memory_session_manager(session_id, actor_id)
        agent = _build_agent(session_manager, gateway)

        start = len(agent.messages)
        try:
            async for _ in agent.stream_async(prompt):
                pass
        finally:
            agent.cleanup()

        answer = _final_answer(agent.messages)
        sources = _tool_results_since(agent.messages, start)
        text, intervened, scores = _check_output(sources, _prompt_text(prompt), answer)
        log.info(f"Output check: sources={len(sources)} scores={scores} intervened={intervened}")
        if intervened and session_manager:
            session_manager.redact_latest_message({"role": "assistant", "content": [{"text": text}]}, agent)
        yield {"response": text, "guardrailIntervened": intervened}

    return app


app = create_app()
if __name__ == "__main__":
    app.run()
