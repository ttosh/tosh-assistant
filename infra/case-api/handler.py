import json
import os

import jwt

ISSUER = f"https://cognito-idp.us-east-2.amazonaws.com/{os.environ['USER_POOL_ID']}"
USER_CLIENT_ID = os.environ["USER_CLIENT_ID"]
_jwks = jwt.PyJWKClient(f"{ISSUER}/.well-known/jwks.json")

CASES = {
    "1001": {"company": "acme", "status": "Open"},
    "1002": {"company": "globex", "status": "Awaiting customer reply"},
    "1003": {"company": "globex", "status": "On hold - missing info"},
}


def _respond(status, body):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def _verify_user_token(token):
    # Cognito access tokens have no aud claim, so check client_id and token_use ourselves
    claims = jwt.decode(
        token,
        _jwks.get_signing_key_from_jwt(token).key,
        algorithms=["RS256"],
        issuer=ISSUER,
        options={"verify_aud": False, "require": ["exp", "iss", "sub"]},
    )
    if claims.get("token_use") != "access" or claims.get("client_id") != USER_CLIENT_ID:
        raise jwt.InvalidTokenError("not a user access token from the expected client")
    if not claims.get("company"):
        raise jwt.InvalidTokenError("no company claim")
    return claims


def lambda_handler(event, context):
    # API Gateway's JWT authorizer already verified the agent's M2M token
    agent = event.get("requestContext", {}).get("authorizer", {}).get("jwt", {}).get("claims", {})
    case_id = (event.get("pathParameters") or {}).get("case_id", "")

    user_token = (event.get("headers") or {}).get("x-user-token", "")
    try:
        user = _verify_user_token(user_token)
    except jwt.PyJWTError as exc:
        print(json.dumps({"case_id": case_id, "denied": "user token", "reason": str(exc)}))
        return _respond(401, {"message": "Unauthorized"})

    case = CASES.get(case_id)
    allowed = case is not None and case["company"] == user["company"]
    print(json.dumps({
        "case_id": case_id,
        "allowed": allowed,
        "agent": {"sub": agent.get("sub"), "jti": agent.get("jti")},
        "user": {"sub": user["sub"], "company": user["company"]},
    }))
    if not allowed:
        # Same answer for "doesn't exist" and "belongs to another tenant", so IDs can't be probed
        return _respond(404, {"case_id": case_id, "status": "Case not found"})
    return _respond(200, {
        "case_id": case_id,
        "status": case["status"],
        "agent": {"sub": agent.get("sub")},
        "user": {"sub": user["sub"], "company": user["company"]},
    })
