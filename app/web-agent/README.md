# web-agent

The agent behind the browser client: a Strands agent on an AgentCore Runtime. It replaces the browser's earlier harness path, because a harness trusts the `actorId` and overrides the caller sends.

## What one request does

1. Reads the actor from the `Authorization` header (`parse.py`). The Runtime's JWT authorizer has already checked the token; the code re-checks `token_use`, `client_id`, `sub` and `company` and builds `company:sub`. A bad or missing token gets "Not authorized."
2. Accepts only `{"prompt": "..."}`. Anything else in the body is ignored, and a missing or blank prompt gets "Bad request."
3. Runs `ApplyGuardrail` on the prompt. It refuses only on content, topic or word policies; PII alone just masks.
4. Gets an on-behalf-of token for the gateway through AgentCore Identity (`@requires_access_token(auth_flow="ON_BEHALF_OF_TOKEN_EXCHANGE")`), opens the gateway's MCP client, loads memory for the actor and builds the agent.
5. Runs the agent with a system prompt that requires a fresh lookup for every case question and forbids guessing.
6. Runs one `ApplyGuardrail` pass on the final answer, with the tool results as grounding sources and the prompt as the query.
7. Returns `{"response": ..., "guardrailIntervened": ...}` as one Server-Sent Event.

## Environment variables

| Variable | Description |
| --- | --- |
| `GATEWAY_URL` | MCP endpoint of the gateway (`https://<gateway-id>.gateway.bedrock-agentcore.<region>.amazonaws.com/mcp`) |
| `MEMORY_AGENTMEMORY_ID` | AgentCore Memory ID (summarization strategy, namespace `/summary/{actorId}/{sessionId}/`) |
| `EXCHANGE_PROVIDER` | AgentCore Identity OAuth2 provider configured for token exchange |
| `ALLOWED_CLIENT_IDS` | Comma-separated Cognito app client IDs the code accepts (the browser's client) |
| `GUARDRAIL_ID`, `GUARDRAIL_VERSION` | Bedrock guardrail with PII masking and contextual grounding |

The Runtime also needs `Authorization` in its request header allowlist, or the code never sees the token.

## Build and deploy

The Runtime runs this code from a ZIP in S3 (Python 3.14, ARM64):

```bash
rm -rf build && mkdir build
uv export --frozen --no-dev --no-hashes --no-emit-project -o build/requirements.txt
uv pip install --python-platform aarch64-manylinux2014 --python-version 3.14 \
  --only-binary=:all: --target build/package -r build/requirements.txt
cd build/package && zip -qr ../web-agent.zip . && cd ../..
zip -qr build/web-agent.zip main.py parse.py memory model -x '*__pycache__*'
```

Upload `build/web-agent.zip` to S3 and point the Runtime at it.
