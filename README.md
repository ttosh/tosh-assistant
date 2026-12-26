# Tosh Assistant

A multi-tenant case-lookup agent on Amazon Bedrock AgentCore, built to work through one question properly: **when an AI agent calls an API on a user's behalf, how does the API know which user, and which tenant, it is really serving?**

This is a learning project, not a product. The case data is invented and hardcoded. What is worth reading is the identity and guardrail design, and the mistakes found along the way.

## What it does

A signed-in user asks about a case ("What is the status of case 1002?"). The agent looks the case up through a protected API and answers. Users belong to a company, and a user must never see another company's cases, whatever they type into the prompt.

## What it demonstrates

### 1. Tenant identity that the model cannot influence

- Users sign in through Amazon Cognito. A pre-token-generation Lambda ([infra/pre-token/handler.py](infra/pre-token/handler.py)) reads the user's company from DynamoDB and adds it to the access token as a `company` claim. It fails closed: no tenant record, no token.
- The AgentCore runtime uses a custom JWT authorizer, so unauthenticated requests never reach the agent code.
- The agent derives its actor ID (`company:sub`) from the verified token ([app/agent/parse.py](app/agent/parse.py)) and re-checks `token_use` and `client_id`, so the code refuses to run if the runtime is ever switched back to IAM auth by mistake.
- The tenant is never a tool argument. The model cannot be talked into supplying a different one.

### 2. Outbound auth with AgentCore Identity, and the confused deputy it exposed

The agent calls the case API with a machine-to-machine token that AgentCore Identity fetches from its token vault (`@requires_access_token` in [app/agent/main.py](app/agent/main.py)). The token is injected into a private function, so it never appears in the tool's input schema.

Testing this with two users from different companies showed the problem: the API saw the same caller (the agent's M2M client) for both, and the vault reused one token across users and sessions. The API had no idea who was asking. That is a confused deputy.

### 3. Two fixes, both enforced where the data lives

**Phase 1: two tokens** ([infra/case-api/handler.py](infra/case-api/handler.py)). API Gateway's JWT authorizer verifies the agent's M2M token. The agent also forwards the caller's own access token in a header, held in a `ContextVar` the model never sees. The Lambda verifies that token against the Cognito JWKS and compares its `company` claim with the case's owner.

```mermaid
sequenceDiagram
    participant U as User
    participant R as AgentCore Runtime
    participant I as AgentCore Identity
    participant A as Case API
    U->>R: prompt + user access token (JWT authorizer)
    R->>I: workload identity
    I-->>R: M2M token (case-api/read)
    R->>A: Authorization: M2M token, X-User-Token: user token
    A->>A: verify both, compare company claim to case owner
    A-->>R: case, or 404
    R->>R: grounding check on the answer
    R-->>U: answer
```

**Phase 2: token exchange through a gateway** ([infra/caseApi/lambda_function.py](infra/caseApi/lambda_function.py), [infra/case-interceptor-test/lambda_function.py](infra/case-interceptor-test/lambda_function.py)). The user's token is exchanged for one that still carries the user's `sub` and `company`, with the agent recorded as the actor. A gateway interceptor copies the bearer token into the tool call as a `_user_token` argument, added after the model has produced the call, and the Lambda verifies it. Enforcement sits in the Lambda because it can be reached three ways (gateway, function URL, direct invoke), and a check in only one of those doors would protect nothing.

In both phases a case that belongs to another tenant returns the same 404 as a case that does not exist, so case IDs cannot be probed.

### 4. An unprotected path, found by testing

While testing the phase 1 fix, a user from the wrong company still got the case. The agent had a second route to the same data: a gateway Lambda tool behind IAM auth that knew nothing about tenants. The model simply picked the other tool. The fix was to remove that tool. The lesson: a tenant check on one path means little until every path to the data has one.

### 5. Guardrails with a grounding check

- A Bedrock guardrail is attached to the model.
- The agent buffers its response instead of streaming it, then calls `ApplyGuardrail` with the tool results as the grounding source, the user's question as the query, and the answer as the content to check. If the answer claims more than the tool returned, the user gets the guardrail's blocked message instead.
- [examples/grounding/](examples/grounding/) has three payloads for the same tool result: a faithful answer, an invented one, and a mildly embellished one.

In the cross-tenant test above, the API refused the request and the model then guessed at an explanation. The grounding check replaced that guess with the generic blocked message.

### 6. Memory scoped per user

AgentCore Memory with a semantic strategy (`/users/{actorId}/facts`) and an episodic one (`/episodes/{actorId}/{sessionId}`). Because the actor ID includes the company, memory is separated by tenant as well as by user ([app/agent/memory/session.py](app/agent/memory/session.py)).

### 7. A browser client

[web/](web/) is a React and TypeScript app (Vite). It signs in with Cognito using authorization code + PKCE, calls the agent with the user's access token, and renders the streamed reply. The AWS event-stream framing is decoded by a small hand-written parser ([web/src/eventstream.ts](web/src/eventstream.ts)) instead of pulling in the AWS SDK.

## Layout

| Path | What |
|---|---|
| `app/agent/` | The agent: Strands on the AgentCore runtime, Python |
| `agentcore/` | AgentCore CLI project: `agentcore.json` (runtime, memory, credential provider, gateway) and the CDK app the CLI deploys |
| `infra/pre-token/` | Cognito pre-token Lambda and its IAM policies |
| `infra/case-api/` | Phase 1 case API Lambda (behind API Gateway) |
| `infra/caseApi/`, `infra/case-interceptor-test/` | Phase 2 case Lambda and gateway interceptor |
| `examples/grounding/` | `ApplyGuardrail` grounding-check payloads |
| `tests/` | Unit tests for the identity and tenant checks |
| `web/` | Browser chat client |

## Running it

The repository is published for reading. Account IDs, pool IDs, client IDs and endpoints are replaced with placeholders (`123456789012`, `us-east-2_EXAMPLE`, `YOUR_...`).

To deploy it you would need your own Cognito user pool (with the pre-token trigger, a resource server and an M2M client), a DynamoDB tenant table, the case API, and a Bedrock guardrail with contextual grounding enabled. Those were created by hand with the AWS CLI and console, and are not defined as infrastructure code here. With those in place, fill in `agentcore/agentcore.json` and `agentcore/aws-targets.json`, then:

```bash
agentcore deploy
```

For the web client, copy `web/.env.example` to `web/.env.local`, fill it in, then run `npm install` and `npm run dev` in `web/`.

## Tests

```bash
python3 -m venv .venv && .venv/bin/pip install -r tests/requirements.txt
.venv/bin/python -m pytest tests
```

The tests run without AWS. They sign real RS256 tokens with a throwaway key and cover the parts that carry the security argument:

- a user from another tenant gets the same 404 as a missing case, on both case APIs
- expired, wrongly signed, wrong-issuer, wrong-client and ID tokens are refused
- the pre-token trigger fails closed when a user has no tenant
- the gateway interceptor overwrites any `_user_token` the model tries to supply
- the agent refuses a request whose token lacks the expected claims

## Known gaps

- The tests are unit tests only. End-to-end behaviour against deployed AWS resources was checked by hand, with two test users in different companies, on every path.
- In phase 1 the forwarded user token is not audience-bound to the case API. Phase 2's token exchange is the answer to that; the main runtime has not been moved to it yet.
- The runtime's execution role can read more of the token vault than it needs.
- Memory can store a case status as a fact and repeat it later, after the real status has changed.
- The supporting AWS resources are not in infrastructure code.
- The system prompt and two of the tools are still the generator's defaults.

## Stack

Amazon Bedrock AgentCore (Runtime, Identity, Gateway, Memory), Bedrock Guardrails, Strands Agents, Amazon Cognito, API Gateway, Lambda, DynamoDB, Python, TypeScript, React, AWS CDK.

## License

[MIT](LICENSE)
