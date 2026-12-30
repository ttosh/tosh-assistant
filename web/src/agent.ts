type Handlers = { onMessageStart: () => void; onText: (text: string) => void }

const RUNTIME_ARN = import.meta.env.VITE_RUNTIME_ARN
const INVOKE_URL = `https://bedrock-agentcore.${import.meta.env.VITE_AWS_REGION}.amazonaws.com/runtimes/${encodeURIComponent(RUNTIME_ARN)}/invocations?qualifier=DEFAULT`

export async function askAgent(accessToken: string, sessionId: string, question: string, handlers: Handlers) {
  const res = await fetch(INVOKE_URL, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessToken}`,
      'X-Amzn-Bedrock-AgentCore-Runtime-Session-Id': sessionId,
    },
    body: JSON.stringify({ prompt: question }),
  })
  if (!res.ok) throw new Error(`Agent returned ${res.status}: ${await res.text()}`)

  const body = await res.text()
  const line = body.split('\n').filter((l) => l.startsWith('data: ')).pop()
  if (!line) throw new Error(`No data in response: ${body}`)
  const parsed = JSON.parse(line.slice(6)) as { response: string; guardrailIntervened: boolean }
  console.log('guardrailIntervened', parsed.guardrailIntervened)
  handlers.onMessageStart()
  handlers.onText(parsed.response)
}