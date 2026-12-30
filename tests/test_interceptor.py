from conftest import load

interceptor = load("gateway_interceptor", "infra/toshWebGatewayInterceptor/lambda_function.py")


def gateway_event(method, arguments=None):
    params = {"name": "get-case"}
    if arguments is not None:
        params["arguments"] = arguments
    return {
        "mcp": {
            "gatewayRequest": {
                "headers": {"Authorization": "Bearer header.e30.signature"},
                "body": {"method": method, "params": params},
            }
        }
    }


def transformed(event):
    return interceptor.lambda_handler(event, None)["mcp"]["transformedGatewayRequest"]["body"]


def test_tool_call_carries_the_callers_token_alongside_the_models_arguments():
    arguments = transformed(gateway_event("tools/call", {"case": "1000"}))["params"]["arguments"]
    assert arguments == {"case": "1000", "_user_token": "header.e30.signature"}


def test_token_overrides_anything_the_model_put_in_that_argument():
    arguments = transformed(gateway_event("tools/call", {"case": "1000", "_user_token": "forged"}))["params"]["arguments"]
    assert arguments["_user_token"] == "header.e30.signature"


def test_other_mcp_methods_are_passed_through_untouched():
    assert "arguments" not in transformed(gateway_event("tools/list"))["params"]
