import json
import os

import jwt

ISSUER = f"https://cognito-idp.us-east-2.amazonaws.com/{os.environ['USER_POOL_ID']}"
ALLOWED_CLIENT_IDS = set(os.environ["ALLOWED_CLIENT_IDS"].split(","))
_jwks = jwt.PyJWKClient(f"{ISSUER}/.well-known/jwks.json")

SAFE_CC_KEYS = {
        "bedrockAgentCoreAwsRequestId",
        "bedrockAgentCoreGatewayId",
        "bedrockAgentCoreMcpMessageId",
        "bedrockAgentCoreMessageVersion",
        "bedrockAgentCoreTargetId",
        "bedrockAgentCoreToolName",
    }

CASES = {
    "1000": {
        "company": "globex",
        "result": "refund issued",
        "notes": [
            "Customer was charged twice for the March invoice.",
            "Keep this case restricted to the billing team.",
        ],
    },
    "1001": {"company": "acme", "result": "resolved", "notes": []},
    "1002": {
        "company": "globex",
        "result": "escalated",
        "notes": ["Customer needs a call back as soon as possible."],
    },
    "1003": {"company": "globex", "result": "on hold", "notes": ["Waiting on the customer's order number.", "Flagged for review."]},
    "1004": {"company": "acme", "result": "on hold", "notes": ["Waiting on the customer's order number."]},
    "1005": {"company": "globex", "result": "replacement sent", "notes": []},
    "1006": {
        "company": "acme",
        "result": "reopened",
        "notes": ["Replacement arrived damaged, courier report filed, a second replacement is needed."],
    },
}


def _respond(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def _token_from(event):
    if event.get("_user_token"):
        return event["_user_token"]
    auth = (event.get("headers") or {}).get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else ""


def _verify(token):
    claims = jwt.decode(
        token,
        _jwks.get_signing_key_from_jwt(token).key,
        algorithms=["RS256"],
        issuer=ISSUER,
        options={"verify_aud": False, "require": ["exp", "iss", "sub"]},
    )
    if claims.get("token_use") != "access" or claims.get("client_id") not in ALLOWED_CLIENT_IDS:
        raise jwt.InvalidTokenError("not a user access token from an allowed client")
    if not claims.get("company"):
        raise jwt.InvalidTokenError("no company claim")
    return claims


def lambda_handler(event, context):
    cc = context.client_context
    custom = (cc.custom or {}) if cc else {}
    print(json.dumps({
        "event_keys": sorted(event.keys()),
        "cc_values": {k: v for k, v in custom.items() if k in SAFE_CC_KEYS},
        "cc_other_keys": sorted(k for k in custom if k not in SAFE_CC_KEYS),
    }))

    case = str(
        event.get("case")
        or (event.get("queryStringParameters") or {}).get("case")
        or json.loads(event.get("body") or "{}").get("case", "")
    )

    try:
        user = _verify(_token_from(event))
    except jwt.PyJWTError as exc:
        print(json.dumps({"decision": "unauthorized", "reason": str(exc)}))
        return _respond(401, {"error": "Unauthorized"})

    found = CASES.get(case)
    allowed = found is not None and found["company"] == user["company"]
    print(json.dumps({"decision": "allow" if allowed else "not_found", "case": case, "sub": user["sub"], "company": user["company"]}))
    if not allowed:
        return _respond(404, {"case": case, "error": "No result found for this case"})

    return {"case": case, **found}