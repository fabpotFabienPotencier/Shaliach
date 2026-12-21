/**
 * CRM pipeline stages for lead progression.
 * Ordered from initial import through to won/lost/suppressed.
 */
export enum CrmStatus {
  IMPORTED = 'IMPORTED',
  RESEARCHED = 'RESEARCHED',
  QUALIFIED = 'QUALIFIED',
  OUTREACH_ELIGIBLE = 'OUTREACH_ELIGIBLE',
  VALIDATED = 'VALIDATED',
  CONTACTED = 'CONTACTED',
  REPLIED = 'REPLIED',
  INTERESTED = 'INTERESTED',
  NEGOTIATION = 'NEGOTIATION',
  MEETING_REQUESTED = 'MEETING_REQUESTED',
  PROPOSAL_SENT = 'PROPOSAL_SENT',
  DEPOSIT_PENDING = 'DEPOSIT_PENDING',
  FOLLOW_UP = 'FOLLOW_UP',
  WON = 'WON',
  LOST = 'LOST',
  SUPPRESSED = 'SUPPRESSED',
}

/** CRM stages that represent an active prospect */
export const ACTIVE_CRM_STATUSES: readonly CrmStatus[] = [
  CrmStatus.CONTACTED,
  CrmStatus.REPLIED,
  CrmStatus.INTERESTED,
  CrmStatus.NEGOTIATION,
  CrmStatus.MEETING_REQUESTED,
  CrmStatus.PROPOSAL_SENT,
  CrmStatus.DEPOSIT_PENDING,
  CrmStatus.FOLLOW_UP,
] as const;

/** CRM stages that represent a closed deal */
export const CLOSED_CRM_STATUSES: readonly CrmStatus[] = [
  CrmStatus.WON,
  CrmStatus.LOST,
  CrmStatus.SUPPRESSED,
] as const;

/** Human-readable labels for CRM stages */
export const CRM_STATUS_LABELS: Record<CrmStatus, string> = {
  [CrmStatus.IMPORTED]: 'Imported',
  [CrmStatus.RESEARCHED]: 'Researched',
  [CrmStatus.QUALIFIED]: 'Qualified',
  [CrmStatus.OUTREACH_ELIGIBLE]: 'Outreach Eligible',
  [CrmStatus.VALIDATED]: 'Validated',
  [CrmStatus.CONTACTED]: 'Contacted',
  [CrmStatus.REPLIED]: 'Replied',
  [CrmStatus.INTERESTED]: 'Interested',
  [CrmStatus.NEGOTIATION]: 'Negotiation',
  [CrmStatus.MEETING_REQUESTED]: 'Meeting Requested',
  [CrmStatus.PROPOSAL_SENT]: 'Proposal Sent',
  [CrmStatus.DEPOSIT_PENDING]: 'Deposit Pending',
  [CrmStatus.FOLLOW_UP]: 'Follow-up',
  [CrmStatus.WON]: 'Won',
  [CrmStatus.LOST]: 'Lost',
  [CrmStatus.SUPPRESSED]: 'Suppressed',
};
