import os

import boto3

TABLE = boto3.resource("dynamodb").Table(os.environ["TENANT_TABLE"])


def lambda_handler(event, context):
    sub = event["request"]["userAttributes"]["sub"]
    item = TABLE.get_item(Key={"sub": sub}, ConsistentRead=True).get("Item")

    # Fail closed: no tenant record means no token, so sign-in fails.
    if not item or not item.get("company"):
        raise Exception("No tenant assigned for this user")  # noqa: TRY002

    event["response"]["claimsAndScopeOverrideDetails"] = {
        "accessTokenGeneration": {
            "claimsToAddOrOverride": {"company": item["company"]}
        }
    }
    return event