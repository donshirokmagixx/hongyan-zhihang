/** Same-origin runtime access. Reading a view never starts a mission or a model. */
export class RuntimeRequestError extends Error {
  readonly status: number
  constructor(message: string, status: number) { super(message); this.status = status }
}

export async function runtimeRequest<T>(url: string, data?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    method: data === undefined ? 'GET' : 'POST',
    headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
    cache: 'no-store', signal,
  })
  const body = await response.json()
  if (!response.ok) throw new RuntimeRequestError(body.message || body.error || `请求失败 ${response.status}`, response.status)
  return body as T
}
