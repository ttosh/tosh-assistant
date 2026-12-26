import pytest

from conftest import load

EVENT = {"request": {"userAttributes": {"sub": "user-1"}}, "response": {}}


@pytest.fixture
def pre_token(monkeypatch, fake_boto3):
    monkeypatch.setenv("TENANT_TABLE", "tenants")
    return load("pre_token", "infra/pre-token/handler.py")


def test_company_from_the_tenant_table_is_added_to_the_access_token(pre_token, fake_boto3):
    fake_boto3.item = {"sub": "user-1", "company": "globex"}
    result = pre_token.lambda_handler({**EVENT, "response": {}}, None)
    claims = result["response"]["claimsAndScopeOverrideDetails"]["accessTokenGeneration"]["claimsToAddOrOverride"]
    assert claims == {"company": "globex"}


@pytest.mark.parametrize("item", [None, {"sub": "user-1"}, {"sub": "user-1", "company": ""}])
def test_sign_in_fails_when_the_user_has_no_tenant(pre_token, fake_boto3, item):
    fake_boto3.item = item
    with pytest.raises(Exception, match="No tenant assigned"):
        pre_token.lambda_handler({**EVENT, "response": {}}, None)
