"""Phase 1 case API: the agent's M2M token is checked by API Gateway, the user's token here."""
import json
import time

import pytest

from conftest import POOL_ID, USER_CLIENT, load


@pytest.fixture
def api(monkeypatch, trust_signing_key):
    monkeypatch.setenv("USER_POOL_ID", POOL_ID)
    monkeypatch.setenv("USER_CLIENT_ID", USER_CLIENT)
    return trust_signing_key(load("case_api_phase1", "infra/case-api/handler.py"))


def call(api, case_id, user_token):
    event = {
        "requestContext": {"authorizer": {"jwt": {"claims": {"sub": "agent-m2m-client"}}}},
        "pathParameters": {"case_id": case_id},
        "headers": {"x-user-token": user_token} if user_token else {},
    }
    response = api.lambda_handler(event, None)
    return response["statusCode"], json.loads(response["body"])


def test_user_reads_a_case_owned_by_their_company(api, make_token):
    status, body = call(api, "1002", make_token(company="globex"))
    assert status == 200
    assert body["status"] == "Awaiting customer reply"
    assert body["user"]["company"] == "globex"


def test_other_tenant_gets_the_same_answer_as_a_missing_case(api, make_token):
    token = make_token(company="acme")
    other_tenant = call(api, "1002", token)
    missing = call(api, "9999", token)
    assert other_tenant[0] == missing[0] == 404
    assert other_tenant[1]["status"] == missing[1]["status"]
    assert "Awaiting customer reply" not in json.dumps(other_tenant[1])


def test_request_without_a_user_token_is_refused(api):
    assert call(api, "1002", None)[0] == 401


def test_token_signed_by_another_key_is_refused(api, make_token, other_key):
    assert call(api, "1002", make_token(key=other_key))[0] == 401


@pytest.mark.parametrize(
    "overrides",
    [
        {"exp": int(time.time()) - 60},
        {"iss": "https://cognito-idp.us-east-2.amazonaws.com/us-east-2_OTHERPOOL"},
        {"client_id": "some-other-client"},
        {"token_use": "id"},
        {"company": None},
    ],
    ids=["expired", "wrong issuer", "wrong client", "id token", "no company claim"],
)
def test_invalid_user_token_is_refused(api, make_token, overrides):
    assert call(api, "1002", make_token(**overrides))[0] == 401
