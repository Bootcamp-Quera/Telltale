export type Role = 'passenger' | 'agent'
export type User = {
  id: number
  username: string
  display_name: string
  role: Role
}
export type Trip = {
  id: number
  origin: string
  destination: string
  started_at: string
  ended_at: string
  vehicle: { id: number; plate: string; model: string; color: string }
}
export type Message = {
  id: number
  sender_type: 'passenger' | 'assistant' | 'agent' | 'system'
  client_message_id: string | null
  reply_to_id?: number | null
  body: string
  status: 'streaming' | 'complete' | 'interrupted'
  created_at: string
}
export type Case = {
  passenger?: { id: number; display_name: string }
  id: number
  tracking_code: string
  item_type: string
  status: 'assistant' | 'waiting_agent' | 'in_progress' | 'closed'
  assignee: { id: number; display_name: string } | null
  trip: Trip
  created_at: string
  updated_at: string
  version: number
  messages?: Message[]
}
export type Note = {
  id: number
  author: { id: number; display_name: string }
  client_note_id: string
  body: string
  created_at: string
}
export type Agent = { id: number; display_name: string }
export type SummaryStatus =
  | 'pending'
  | 'ready'
  | 'approved'
  | 'rejected'
  | 'failed'
export type Summary = {
  id: number
  case_id: number
  last_message_id: number
  latest_message_id: number | null
  is_outdated: boolean
  status: SummaryStatus
  item_details: string | null
  unclear_points: string | null
  suggested_question: string | null
  created_at: string
}
export type SummaryApprovePayload = {
  item_details: string
  unclear_points: string
  suggested_question: string
}
