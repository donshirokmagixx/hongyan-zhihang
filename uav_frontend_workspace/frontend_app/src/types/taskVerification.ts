/** Saved verification describes recorded facts; it never authorizes execution. */
export interface VerificationSource {
  kind: 'mission' | 'observation_task'
  id: string
  runId: string | null
}

export type VerificationState = 'satisfied' | 'violated' | 'unknown' | 'blocked'

export interface VerificationNode {
  nodeId: string
  label: string
  predicate: string
  temporalScope: 'historical_fact' | 'current_state'
  [key: string]: unknown
}

export interface VerificationNodeResult {
  nodeId: string
  state: VerificationState
  factState: string
  reasons: string[]
  acceptedEvidenceIds: string[]
  rejectedEvidence: Array<Record<string, unknown>>
  [key: string]: unknown
}

export interface TaskVerification {
  schemaVersion: '1.0'
  verificationId: string
  createdAt: string
  asOf: string
  source: VerificationSource
  subject: 'operational_flow' | 'semantic_requirements'
  contractSha256: string
  graph: {
    source: VerificationSource
    nodes: VerificationNode[]
    edges: Array<{ from: string; to: string; kind: 'evidence' | 'order' }>
    [key: string]: unknown
  }
  evaluation: {
    source?: VerificationSource
    nodes: VerificationNodeResult[]
    overallState: 'satisfied' | 'unknown' | 'violated'
    missingNodeIds: string[]
    violatedNodeIds: string[]
    executionEligible: false
    acceptedAsCompletionEvidence: false
    [key: string]: unknown
  }
  semanticSummary: { state: 'unknown'; reason: string }
  sourceIssues: Array<string | { code: string; [key: string]: unknown }>
  snapshotOnly: true
  executionEligible: false
  acceptedAsCompletionEvidence: false
  comparison: null | {
    previousVerificationId: string
    changedNodeIds: string[]
    impact: {
      evidenceAffectedNodeIds: string[]
      orderRecheckNodeIds: string[]
      unaffectedNodeIds: string[]
      [key: string]: unknown
    }
  }
  [key: string]: unknown
}

export interface VerificationSummary {
  id?: string
  verificationId?: string
  source: VerificationSource
  createdAt: string
  subject: TaskVerification['subject']
  overallState: TaskVerification['evaluation']['overallState']
}

export interface VerificationRequest {
  requestId: string
  source: VerificationSource
  previousVerificationId?: string
}
