import type {
  DemoAstarStartRequest,
  DemoAstarStatusResponse,
  DemoRlStartRequest,
  DemoRlStatusResponse,
  DemoUe4OpenRequest,
} from '@/types/demoExecution'
import type { DemoCameraFrame } from '@/types/demoCamera'

async function requestJson<TResponse>(
  endpoint: string,
  method: 'GET' | 'POST',
  body?: unknown,
) {
  const response = await fetch(endpoint, {
    method,
    headers: body
      ? {
          'Content-Type': 'application/json',
        }
      : undefined,
    body: body ? JSON.stringify(body) : undefined,
  })

  const payload = (await response.json().catch(() => null)) as
    | (TResponse & { error?: string })
    | null

  if (!response.ok) {
    throw new Error(payload?.error ?? `Request failed with status ${response.status}.`)
  }

  if (!payload) {
    throw new Error('Request completed without a JSON payload.')
  }

  return payload as TResponse
}

export function openDemoUe4(request: DemoUe4OpenRequest = {}) {
  return requestJson<DemoAstarStatusResponse>('/api/demo/ue4/open', 'POST', request)
}

export function startAstarDemo(request: DemoAstarStartRequest) {
  return requestJson<DemoAstarStatusResponse>('/api/demo/astar/start', 'POST', request)
}

export function getAstarDemoStatus() {
  return requestJson<DemoAstarStatusResponse>('/api/demo/astar/status', 'GET')
}

export function stopAstarDemo() {
  return requestJson<DemoAstarStatusResponse>('/api/demo/astar/stop', 'POST')
}

export function startRlDemo(request: DemoRlStartRequest) {
  return requestJson<DemoRlStatusResponse>('/api/demo/rl/start', 'POST', request)
}

export function getRlDemoStatus() {
  return requestJson<DemoRlStatusResponse>('/api/demo/rl/status', 'GET')
}

export function stopRlDemo() {
  return requestJson<DemoRlStatusResponse>('/api/demo/rl/stop', 'POST')
}

export function subscribeRlDemoStatus(
  onMessage: (payload: DemoRlStatusResponse) => void,
  onLifecycle?: {
    onOpen?: () => void
    onClose?: () => void
    onError?: () => void
  },
) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const socket = new WebSocket(`${protocol}//${window.location.host}/ws/demo/rl`)
  let disposed = false

  socket.addEventListener('open', () => {
    if (disposed) {
      socket.close()
      return
    }
    onLifecycle?.onOpen?.()
  })

  socket.addEventListener('message', (event) => {
    try {
      const payload = JSON.parse(event.data) as DemoRlStatusResponse
      onMessage(payload)
    } catch {
      onLifecycle?.onError?.()
    }
  })

  socket.addEventListener('close', () => {
    onLifecycle?.onClose?.()
  })

  socket.addEventListener('error', () => {
    onLifecycle?.onError?.()
  })

  return () => {
    disposed = true
    if (socket.readyState === WebSocket.OPEN) {
      socket.close()
    }
  }
}

export function subscribeDemoCameraFeed(
  strategy: 'astar' | 'rl',
  onMessage: (payload: DemoCameraFrame) => void,
  onLifecycle?: {
    onOpen?: () => void
    onClose?: () => void
    onError?: () => void
  },
) {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const socket = new WebSocket(
    `${protocol}//${window.location.host}/ws/demo/camera?strategy=${strategy}`,
  )
  let disposed = false

  socket.addEventListener('open', () => {
    if (disposed) {
      socket.close()
      return
    }
    onLifecycle?.onOpen?.()
  })

  socket.addEventListener('message', (event) => {
    try {
      const payload = JSON.parse(event.data) as DemoCameraFrame
      onMessage(payload)
    } catch {
      onLifecycle?.onError?.()
    }
  })

  socket.addEventListener('close', () => {
    onLifecycle?.onClose?.()
  })

  socket.addEventListener('error', () => {
    onLifecycle?.onError?.()
  })

  return () => {
    disposed = true
    if (socket.readyState === WebSocket.OPEN) {
      socket.close()
    }
  }
}
