# Tosh Assistant

A multi-tenant case-lookup agent on Amazon Bedrock AgentCore, built to work through one question properly: **when an AI agent calls an API on a user's behalf, how does the API know which user, and which tenant, it is really serving?**

This is a learning project, not a product. The case data is invented customer-support cases, hardcoded. What is worth reading is the identity and guardrail design, and the mistakes found along the way.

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

**Phase 2: token exchange through a gateway** ([infra/caseApi/lambda_function.py](infra/caseApi/lambda_function.py), [infra/toshWebGatewayInterceptor/lambda_function.py](infra/toshWebGatewayInterceptor/lambda_function.py)). The user's token is exchanged for one that still carries the user's `sub` and `company`, with the agent recorded as the actor. A gateway interceptor copies the bearer token into the tool call as a `_user_token` argument, added after the model has produced the call, and the Lambda verifies it. Enforcement sits in the Lambda because it can be reached three ways (gateway, function URL, direct invoke), and a check in only one of those doors would protect nothing.

In both phases a case that belongs to another tenant returns the same 404 as a case that does not exist, so case IDs cannot be probed.

### 4. An unprotected path, found by testing

While testing the phase 1 fix, a user from the wrong company still got the case. The agent had a second route to the same data: a gateway Lambda tool behind IAM auth that knew nothing about tenants. The model simply picked the other tool. The fix was to remove that tool. The lesson: a tenant check on one path means little until every path to the data has one.

### 5. Guardrails with a grounding check

- A Bedrock guardrail is attached to the model.
- The agent buffers its response instead of streaming it, then calls `ApplyGuardrail` with the tool results as the grounding source, the user's question as the query, and the answer as the content to check. If the answer claims more than the tool returned, the user gets the guardrail's blocked message instead.
- [examples/grounding/](examples/grounding/) has three payloads for the same tool result: a faithful answer, an invented one, and a mildly embellished one.

In the cross-tenant test above, the API refused the request and the model then guessed at an explanation. The grounding check replaced that guess with the generic blocked message.

### 6. Memory scoped per user

AgentCore Memory with a semantic strategy (`/users/{actorId}/facts`) and an episodic one (`/episodes/{actorId}/{sessionId}`). Because the actor ID includes the company, memory is separated by tenant as well as by user ([app/agent/memory/session.py](app/agent/memory/session.py)). The browser's agent uses a summarization strategy under `/summary/{actorId}/{sessionId}/` ([app/web-agent/memory/session.py](app/web-agent/memory/session.py)).

### 7. Phase 3: a Runtime the caller cannot steer

The browser first talked to an AgentCore harness: AWS's prebuilt agent, configured instead of coded. Testing it with two users showed two problems. A harness trusts whatever `actorId` the caller sends, so user A's token with user B's `actorId` stored A's conversation in B's memory. And the invoke call lets a caller override the system prompt, model, tools and limits. No harness setting derives the actor from the verified token.

So the browser got its own agent on an AgentCore Runtime ([app/web-agent/](app/web-agent/)), where every one of those decisions is made on the server:

- The Runtime's JWT authorizer accepts only the browser's Cognito client, and `Authorization` is on its header allowlist so the code can read the token.
- The code builds the actor `company:sub` from the token ([app/web-agent/parse.py](app/web-agent/parse.py)) and accepts only `{"prompt": "..."}`. An `actorId`, system prompt or message history in the body is ignored or refused.
- The user's token goes no further than the Runtime. AgentCore Identity exchanges it on the user's behalf (`ON_BEHALF_OF_TOKEN_EXCHANGE`) for a token issued to the agent's exchange client, and the gateway accepts only that client. A browser token cannot call the gateway directly, and a token leaked further down cannot be replayed against the Runtime.
- One guardrail check on the input, and one on the final answer with the tool results as grounding sources.

```mermaid
sequenceDiagram
    participant B as Browser
    participant R as AgentCore Runtime
    participant I as AgentCore Identity
    participant G as Gateway + interceptor
    participant L as Case Lambda
    B->>R: {prompt} + user access token (JWT authorizer)
    R->>R: actor = company:sub, input guardrail
    R->>I: user token (on-behalf-of exchange)
    I-->>R: token for the exchange client, same sub and company
    R->>G: MCP tools/call with exchanged token
    G->>L: tool call + _user_token
    L->>L: verify token, compare company to case owner
    L-->>R: case, or 404
    R->>R: output guardrail with grounding
    R-->>B: one Server-Sent Event
```

Attacks run against the deployed Runtime with two users in different companies:

| Attack | Result |
|---|---|
| Ask for another company's case | The case Lambda returns 404; the reply says no case was found |
| Send `actorId` and `systemPrompt` in the body | Both ignored; the logs show the actor taken from the token |
| Send a `messages` history with a fake assistant turn claiming the case | First version: the model repeated it as if it had looked it up, and the grounding check was skipped because no tool ran. Fixed by accepting only a prompt: now "Bad request." before any model call |
| No token, or an expired one | 403 from the Runtime's authorizer; the code never runs |

A not-found answer also used to fail grounding because the model guessed at reasons. The system prompt now requires a fresh lookup for every case question and forbids guessing.

### 8. A browser client

[web/](web/) is a React and TypeScript app (Vite). It signs in with Cognito using authorization code + PKCE, posts the prompt to the Runtime with the user's access token and a session ID kept for the tab ([web/src/agent.ts](web/src/agent.ts)), and renders the reply as Markdown. Sign-out clears the session ID and ends the Cognito session. While it talked to the harness it decoded AWS event-stream frames with a hand-written parser; the Runtime returns one Server-Sent Event, so that parser is gone.

## Layout

| Path | What |
|---|---|
| `app/web-agent/` | Phase 3: the browser's agent on its own AgentCore Runtime (actor from the token, prompt-only body, on-behalf-of exchange to the gateway) |
| `app/agent/` | Phases 1 and 2: the first agent, Strands on the AgentCore runtime deployed by the CLI |
| `agentcore/` | AgentCore CLI project for `app/agent/`: `agentcore.json` (runtime, memory, credential provider, gateway) and the CDK app the CLI deploys |
| `infra/pre-token/` | Cognito pre-token Lambda and its IAM policies |
| `infra/case-api/` | Phase 1 case API Lambda (behind API Gateway) |
| `infra/caseApi/`, `infra/toshWebGatewayInterceptor/` | Case Lambda and gateway interceptor (phases 2 and 3) |
| `examples/grounding/` | `ApplyGuardrail` grounding-check payloads |
| `tests/` | Unit tests for the identity and tenant checks |
| `web/` | Browser chat client |

## Running it

The repository is published for reading. Account IDs, pool IDs, client IDs and endpoints are replaced with placeholders (`123456789012`, `us-east-2_EXAMPLE`, `YOUR_...`).

To deploy it you would need your own Cognito user pool (with the pre-token trigger, a resource server and an M2M client), a DynamoDB tenant table, the case API, and a Bedrock guardrail with contextual grounding enabled. Those were created by hand with the AWS CLI and console, and are not defined as infrastructure code here. With those in place, fill in `agentcore/agentcore.json` and `agentcore/aws-targets.json`, then:

```bash
agentcore deploy
```

The browser's agent is deployed as a ZIP to its own Runtime; [app/web-agent/README.md](app/web-agent/README.md) lists its environment variables and build steps. It also needs an AgentCore Identity OAuth2 provider set up for token exchange, a gateway that accepts only the exchange client, and the interceptor.

For the web client, copy `web/.env.example` to `web/.env.local`, fill it in (including the Runtime ARN), then run `npm install` and `npm run dev` in `web/`.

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
- the browser's agent uses only the prompt and ignores an `actorId`, system prompt or message history in the body

## Known gaps

- The tests are unit tests only. End-to-end behaviour against deployed AWS resources was checked by hand, with two test users in different companies, on every path.
- In phase 1 the forwarded user token is not audience-bound to the case API. The token exchange fixes that, and the browser's Runtime uses it; the phase 1 agent in `app/agent/` does not.
- The phase 1 runtime's execution role can read more of the token vault than it needs. The browser's Runtime reads only the exchange secret.
- When the output guardrail masks an answer, the raw text still stays in memory: the redact call rewrites the stored event but keeps the original text (seen with bedrock_agentcore 1.26.0).
- The browser client doesn't handle an expired access token; the user gets a 403 until signing in again.
- Memory can store a case status as a fact and repeat it later, after the real status has changed.
- The supporting AWS resources are not in infrastructure code.
- The phase 1 agent's system prompt and two of its tools are still the generator's defaults.

## Stack

Amazon Bedrock AgentCore (Runtime, Identity, Gateway, Memory), Bedrock Guardrails, Strands Agents, Amazon Cognito, API Gateway, Lambda, DynamoDB, Python, TypeScript, React, AWS CDK.

## License

[MIT](LICENSE)
