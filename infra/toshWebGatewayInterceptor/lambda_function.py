import base64
import json

def claims_of(auth_header):
    if not auth_header or not auth_header.lower().startswith("bearer "):
        return None
    payload = auth_header.split(" ", 1)[1].split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))

def lambda_handler(event, context):
    req = (event.get("mcp") or {}).get("gatewayRequest") or {}
    headers = {k.lower(): v for k, v in (req.get("headers") or {}).items()}
    claims = claims_of(headers.get("authorization"))
    body = req.get("body") or {}

    print(json.dumps({
        "event_keys": sorted(event.keys()),
        "request_keys": sorted(req.keys()),
        "header_names": sorted(headers.keys()),
        "claim_names": sorted(claims.keys()) if claims else None,
        "sub": claims and claims.get("sub"),
        "client_id": claims and claims.get("client_id"),
        "company": claims and claims.get("company"),
        "act": claims and claims.get("act"),
        "mcp_method": body.get("method"),
        "tool": (body.get("params") or {}).get("name"),
        "arguments": (body.get("params") or {}).get("arguments"),
        "context_keys": sorted((req.get("context") or {}).keys()),
    }))

    if body.get("method") == "tools/call":
        token = headers.get("authorization", "").split(" ", 1)[-1]
        body.setdefault("params", {}).setdefault("arguments", {})["_user_token"] = token

    return {
        "interceptorOutputVersion": "1.0",
        "mcp": {"transformedGatewayRequest": {"body": body}},
    }
