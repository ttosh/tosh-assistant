import base64
import json
import os

EXPECTED_CLIENT_IDS = set(os.environ["ALLOWED_CLIENT_IDS"].split(","))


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
        or claims.get("client_id") not in EXPECTED_CLIENT_IDS
    ):
        raise Unauthenticated("unexpected token")

    sub = claims.get("sub")
    if not sub:
        raise Unauthenticated("token has no sub")

    company = claims.get("company")
    if not company:
        raise Unauthenticated("token has no company")

    return f"{company}:{sub}"

def parse_payload(payload: dict) -> str:
    if not isinstance(payload, dict):
        raise TypeError("payload must be a JSON object")
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    return prompt
