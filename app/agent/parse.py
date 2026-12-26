import base64
import json
import os
from typing import Any

EXPECTED_CLIENT_ID = os.environ["ALLOWED_CLIENT_ID"]


class Unauthenticated(Exception):
    """No usable verified identity on the request."""


def bearer_token_from_headers(headers: dict[str, str]) -> str:
    # Case-insensitive lookup: we saw "Authorization", but HTTP header names aren't case-sensitive.
    auth = next((v for k, v in headers.items() if k.lower() == "authorization"), None)
    if not auth or not auth.startswith("Bearer "):
        raise Unauthenticated("missing bearer token")
    return auth.removeprefix("Bearer ").strip()


def actor_id_from_headers(headers: dict[str, str]) -> str:
    token = bearer_token_from_headers(headers)
    try:
        segment = token.split(".")[1]
        segment += "=" * (-len(segment) % 4)
        claims = json.loads(base64.urlsafe_b64decode(segment))
    except (IndexError, ValueError) as exc:
        raise Unauthenticated("malformed token") from exc

    # The runtime already verified the signature, issuer, client and expiry.
    # These checks make the code refuse if the runtime is ever switched back to IAM by mistake.
    if (
        claims.get("token_use") != "access"
        or claims.get("client_id") != EXPECTED_CLIENT_ID
    ):
        raise Unauthenticated("unexpected token")

    sub = claims.get("sub")
    if not sub:
        raise Unauthenticated("token has no sub")

    company = claims.get("company")
    if not company:
        raise Unauthenticated("token has no company")

    return f"{company}:{sub}"


def _strip_trailing_tool_use(messages: Any) -> list[dict]:
    """Strip toolUse blocks from the tail until the last message has none."""
    if not isinstance(messages, list):
        raise ValueError("messages must be a list")

    messages = list(messages)
    while messages:
        last = messages[-1]
        if not isinstance(last, dict):
            raise ValueError("each message must be an object")
        original_content = last.get("content", [])
        if not isinstance(original_content, list) or not all(
            isinstance(block, dict) for block in original_content
        ):
            raise ValueError(
                "each message content value must be a list of content blocks"
            )

        content = [block for block in original_content if "toolUse" not in block]
        if len(content) == len(original_content):
            break
        if content:
            messages[-1] = {**last, "content": content}
            break
        messages.pop()

    return messages


def parse_payload(payload: dict):
    """Accept a caller-supplied message history or a plain prompt string."""
    if not isinstance(payload, dict):
        raise ValueError("payload must be a JSON object")
    if "messages" in payload:
        return _strip_trailing_tool_use(payload["messages"])
    prompt = payload.get("prompt", "")
    if not isinstance(prompt, str):
        raise ValueError("prompt must be a string")
    return prompt
