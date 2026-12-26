import base64
import json

import pytest

from conftest import USER_CLIENT, load


@pytest.fixture
def parse(monkeypatch):
    monkeypatch.setenv("ALLOWED_CLIENT_ID", USER_CLIENT)
    return load("agent_parse", "app/agent/parse.py")


def bearer(**overrides):
    claims = {"token_use": "access", "client_id": USER_CLIENT, "sub": "user-1", "company": "globex"}
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"Bearer header.{payload}.signature"


def test_actor_id_combines_company_and_user(parse):
    assert parse.actor_id_from_headers({"Authorization": bearer()}) == "globex:user-1"


def test_header_name_is_case_insensitive(parse):
    assert parse.actor_id_from_headers({"authorization": bearer()}) == "globex:user-1"


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Basic abc"},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Bearer a.!!!.c"},
    ],
)
def test_missing_or_malformed_token_is_refused(parse, headers):
    with pytest.raises(parse.Unauthenticated):
        parse.actor_id_from_headers(headers)


@pytest.mark.parametrize(
    "overrides",
    [
        {"client_id": "some-other-client"},
        {"token_use": "id"},
        {"sub": None},
        {"company": None},
    ],
)
def test_token_without_the_expected_claims_is_refused(parse, overrides):
    with pytest.raises(parse.Unauthenticated):
        parse.actor_id_from_headers({"Authorization": bearer(**overrides)})


def test_plain_prompt_is_returned(parse):
    assert parse.parse_payload({"prompt": "What is the status of case 1002?"}) == "What is the status of case 1002?"


@pytest.mark.parametrize("payload", ["a string", {"prompt": 42}, {"messages": "not a list"}])
def test_invalid_payload_is_rejected(parse, payload):
    with pytest.raises(ValueError):
        parse.parse_payload(payload)


def test_trailing_tool_use_is_stripped_from_supplied_history(parse):
    question = {"role": "user", "content": [{"text": "status of 1002?"}]}
    dangling = {"role": "assistant", "content": [{"toolUse": {"name": "get_case_status_api"}}]}
    assert parse.parse_payload({"messages": [question, dangling]}) == [question]


def test_text_is_kept_when_only_the_tool_use_block_is_stripped(parse):
    mixed = {"role": "assistant", "content": [{"text": "Checking."}, {"toolUse": {"name": "x"}}]}
    assert parse.parse_payload({"messages": [mixed]}) == [{"role": "assistant", "content": [{"text": "Checking."}]}]
