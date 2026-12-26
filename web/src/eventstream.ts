export type StreamEvent = { headers: Record<string, string>; payload: unknown }

const FIXED_SIZES: Record<number, number> = { 0: 0, 1: 0, 2: 1, 3: 2, 4: 4, 5: 8, 8: 8, 9: 16 }
const utf8 = new TextDecoder()

function parseHeaders(bytes: Uint8Array): Record<string, string> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  const headers: Record<string, string> = {}
  let i = 0
  while (i < bytes.length) {
    const nameLength = view.getUint8(i)
    i += 1
    const name = utf8.decode(bytes.subarray(i, i + nameLength))
    i += nameLength
    const type = view.getUint8(i)
    i += 1
    if (type === 6 || type === 7) {
      const valueLength = view.getUint16(i)
      i += 2
      headers[name] = utf8.decode(bytes.subarray(i, i + valueLength))
      i += valueLength
    } else {
      i += FIXED_SIZES[type]
    }
  }
  return headers
}

export function createFrameDecoder(onEvent: (event: StreamEvent) => void) {
  let buffer = new Uint8Array(0)

  return (chunk: Uint8Array) => {
    const merged = new Uint8Array(buffer.length + chunk.length)
    merged.set(buffer)
    merged.set(chunk, buffer.length)
    buffer = merged

    while (buffer.length >= 4) {
      const view = new DataView(buffer.buffer, buffer.byteOffset, buffer.byteLength)
      const totalLength = view.getUint32(0)
      if (buffer.length < totalLength) break

      const headersLength = view.getUint32(4)
      const headers = parseHeaders(buffer.subarray(12, 12 + headersLength))
      const payloadBytes = buffer.subarray(12 + headersLength, totalLength - 4)
      onEvent({ headers, payload: payloadBytes.length ? JSON.parse(utf8.decode(payloadBytes)) : null })

      buffer = buffer.slice(totalLength)
    }
  }
}