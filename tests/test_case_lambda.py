"""Phase 2 case Lambda: reachable through the gateway, a function URL and direct invoke."""
import json
import types

import pytest

from conftest import POOL_ID, USER_CLIENT, load

CONTEXT = types.SimpleNamespace(client_context=None)


@pytest.fixture
def case_lambda(monkeypatch, trust_signing_key):
    monkeypatch.setenv("USER_POOL_ID", POOL_ID)
    monkeypatch.setenv("ALLOWED_CLIENT_IDS", f"{USER_CLIENT},web-client")
    return trust_signing_key(load("case_lambda_phase2", "infra/caseApi/lambda_function.py"))


def test_gateway_path_reads_the_token_from_the_injected_argument(case_lambda, make_token):
    result = case_lambda.lambda_handler({"case": "1000", "_user_token": make_token(company="globex")}, CONTEXT)
    assert result["case"] == "1000"
    assert result["status"] == "refund issued"


def test_function_url_path_reads_the_token_from_the_authorization_header(case_lambda, make_token):
    event = {
        "queryStringParameters": {"case": "1001"},
        "headers": {"authorization": f"Bearer {make_token(company='acme')}"},
    }
    assert case_lambda.lambda_handler(event, CONTEXT)["status"] == "resolved"


def test_other_tenant_gets_the_same_answer_as_a_missing_case(case_lambda, make_token):
    token = make_token(company="acme")
    other_tenant = case_lambda.lambda_handler({"case": "1000", "_user_token": token}, CONTEXT)
    missing = case_lambda.lambda_handler({"case": "9999", "_user_token": token}, CONTEXT)
    assert other_tenant["statusCode"] == missing["statusCode"] == 404
    assert json.loads(other_tenant["body"])["error"] == json.loads(missing["body"])["error"]
    assert "refund" not in other_tenant["body"]


def test_every_allowed_client_is_accepted(case_lambda, make_token):
    token = make_token(client_id="web-client", company="globex")
    assert case_lambda.lambda_handler({"case": "1005", "_user_token": token}, CONTEXT)["status"] == "replacement sent"


@pytest.mark.parametrize(
    "event",
    [
        {"case": "1000"},
        {"case": "1000", "_user_token": "not-a-jwt"},
        {"case": "1000", "headers": {"authorization": "Basic abc"}},
    ],
    ids=["no token", "garbage token", "not a bearer token"],
)
def test_direct_invoke_without_a_valid_token_is_refused(case_lambda, event):
    assert case_lambda.lambda_handler(event, CONTEXT)["statusCode"] == 401


def test_token_from_a_client_that_is_not_allowed_is_refused(case_lambda, make_token):
    event = {"case": "1000", "_user_token": make_token(client_id="some-other-client")}
    assert case_lambda.lambda_handler(event, CONTEXT)["statusCode"] == 401
