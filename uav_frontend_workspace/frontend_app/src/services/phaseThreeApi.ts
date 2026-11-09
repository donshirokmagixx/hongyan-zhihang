import type {
  NormalizedVoiceTranscription,
  ReportSummaryApiRequest,
  ReportSummaryApiResponse,
  TaskParseApiRequest,
  TaskParseApiResponse,
  VoiceSpeakApiRequest,
  VoiceSpeakApiResponse,
  VoiceTranscribeApiRequest,
} from '@/types/phaseThreeApi'

async function requestJson<TResponse>(
  endpoint: string,
  body: unknown,
) {
  const response = await fetch(endpoint, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(body),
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

export function parseTask(request: TaskParseApiRequest) {
  return requestJson<TaskParseApiResponse>('/api/task/parse', request)
}

export function summarizeReport(request: ReportSummaryApiRequest) {
  return requestJson<ReportSummaryApiResponse>('/api/report/summary', request)
}

export async function transcribeVoice(
  request: VoiceTranscribeApiRequest,
): Promise<NormalizedVoiceTranscription> {
  const payload = await requestJson<
    | NormalizedVoiceTranscription
    | {
        transcript?: string
        language?: string
      }
  >('/api/voice/transcribe', request)

  if ('text' in payload && typeof payload.text === 'string') {
    return {
      text: payload.text,
      language: payload.language || 'zh',
    }
  }

  const fallbackPayload = payload as {
    transcript?: string
    language?: string
  }

  return {
    text:
      typeof fallbackPayload.transcript === 'string'
        ? fallbackPayload.transcript
        : '',
    language: fallbackPayload.language || 'zh',
  }
}

export function speakText(request: VoiceSpeakApiRequest) {
  return requestJson<VoiceSpeakApiResponse>('/api/voice/speak', request)
}
