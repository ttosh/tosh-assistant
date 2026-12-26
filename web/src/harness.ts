import { createFrameDecoder } from './eventstream'

type Handlers = { onMessageStart: () => void; onText: (text: string) => void }

const HARNESS_ARN = import.meta.env.VITE_HARNESS_ARN
const INVOKE_URL = `https://bedrock-agentcore.${import.meta.env.VITE_AWS_REGION}.amazonaws.com/harnesses/invoke?harnessArn=${encodeURIComponent(HARNESS_ARN)}`

export async function askHarness(accessToken: string, sessionId: string, question: string, handlers: Handlers) {
  const res = await fetch(INVOKE_URL, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${accessToken}`,
      'X-Amzn-Bedrock-AgentCore-Runtime-Session-Id': sessionId,
    },
    body: JSON.stringify({ messages: [{ role: 'user', content: [{ text: question }] }] }),
  })
  if (!res.ok) throw new Error(`Harness returned ${res.status}: ${await res.text()}`)

  const decode = createFrameDecoder(({ headers, payload }) => {
    console.log(headers[':event-type'], payload)
    if (headers[':event-type'] === 'messageStart') handlers.onMessageStart()
    const text = (payload as { delta?: { text?: string } } | null)?.delta?.text
    if (text) handlers.onText(text)
  })

  const reader = res.body!.getReader()
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    decode(value)
  }
}