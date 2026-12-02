export async function request<T>(url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const result = await fetch(url, {
    method: body ? 'POST' : 'GET', headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined, signal,
  })
  if (!result.ok) {
    const data = await result.json().catch(() => ({}))
    const detail = typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || `HTTP ${result.status}`)
    throw new Error(detail)
  }
  return result.json() as Promise<T>
}

export function download(value: unknown, filename: string) {
  const blob = new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url; link.download = filename; link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export const time = (us: number | null | undefined) => us == null ? '—' : us >= 1000 ? `${(us / 1000).toFixed(2)} ms` : `${us.toFixed(0)} µs`
