# Agent

The Strands agent that runs on the AgentCore runtime.

| File | What |
|---|---|
| `main.py` | Entrypoint: identity checks, tools, the case API call, and the grounding check on the final answer |
| `parse.py` | Reads the actor ID from the verified token and validates the request payload |
| `memory/session.py` | AgentCore Memory session manager, scoped by actor and session |
| `model/load.py` | Bedrock model with the guardrail attached |
| `policies/apply-guardrail.json` | Extra IAM policy so the runtime can call `ApplyGuardrail` |

Environment variables (set in `agentcore/agentcore.json`): `CASE_API_URL`, `ALLOWED_CLIENT_ID`, `GUARDRAIL_ID`, `GUARDRAIL_VERSION`. The AgentCore CLI sets the memory and credential provider variables itself.
