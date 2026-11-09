import type { FpvCatalog, FpvConfig, FpvDataset, FpvDatasetDetail, FpvImportRequest, FpvRun } from '@/types/fpv'

const prefix = '/api/fpv'
async function request<T>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${prefix}${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: signal ?? AbortSignal.timeout(20000),
  })
  const payload: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const data = payload as { error?: string; message?: string } | null
    throw new Error(data?.error || data?.message || `请求失败（${response.status}）`)
  }
  return payload as T
}

export const fpvApi = {
  health: (signal?: AbortSignal) => request<{ service: string; ready: boolean }>('/health', undefined, signal),
  catalog: (signal?: AbortSignal) => request<FpvCatalog>('/catalog', undefined, signal),
  list: (signal?: AbortSignal) => request<{ runs: FpvRun[] }>('/runs', undefined, signal),
  get: (id: string, signal?: AbortSignal) => request<FpvRun>(`/runs/${encodeURIComponent(id)}`, undefined, signal),
  create: (config: FpvConfig) => request<FpvRun>('/runs', config),
  importEvaluation: (data: FpvImportRequest) => request<FpvRun>('/import-evaluation', data),
  datasets: (signal?: AbortSignal) => request<{ datasets: FpvDataset[] }>('/datasets', undefined, signal),
  dataset: (id: string, signal?: AbortSignal) => request<FpvDatasetDetail>(`/datasets/${encodeURIComponent(id)}`, undefined, signal),
  datasetDownloadUrl: (id: string) => `${prefix}/datasets/${encodeURIComponent(id)}/download`,
  cancel: (id: string) => request<FpvRun>(`/runs/${encodeURIComponent(id)}/cancel`, {}),
  repeat: (id: string) => request<FpvRun>(`/runs/${encodeURIComponent(id)}/repeat`, {}),
  exportUrl: (id: string) => `${prefix}/runs/${encodeURIComponent(id)}/export`,
}
