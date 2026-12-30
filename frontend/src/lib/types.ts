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
  vehicle: Vehicle
}
export type Vehicle = {
  id: number
  plate: string
  model: string
  color: string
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
  item_type: ItemType
  status: 'assistant' | 'waiting_agent' | 'in_progress' | 'closed'
  assignee: { id: number; display_name: string } | null
  trip: Trip
  created_at: string
  updated_at: string
  version: number
  messages?: Message[]
  reservation?: Reservation | null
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

export type ItemType =
  | 'headphones'
  | 'phone'
  | 'bag'
  | 'wallet'
  | 'keys'
  | 'clothing'
  | 'other'

export type ItemStatus = 'available' | 'reserved' | 'delivered'
export type ReservationStatus = 'active' | 'cancelled' | 'delivered'
export type MatchReason =
  | 'same_vehicle'
  | 'close_in_time'
  | 'same_item_type'
  | 'similar_description'

export type DriverReport = {
  id: number
  tracking_code: string
  item_id: number
  vehicle: Vehicle
  item_type: ItemType
  description: string
  found_location: string
  found_at: string
  private_mark: string
  created_at: string
}

export type Reservation = {
  id: number
  item_id: number
  case_id: number
  case_tracking_code: string
  item_tracking_codes: string[]
  status: ReservationStatus
  created_at: string
}

export type FoundItem = {
  id: number
  status: ItemStatus
  reservation: Reservation | null
  reports: DriverReport[]
}

export type ItemEventType =
  | 'item_reserved'
  | 'reservation_cancelled'
  | 'item_delivered'
  | 'report_updated'
  | 'reports_merged'

export type ItemEvent = {
  id: number
  event_type: ItemEventType
  actor: { id: number; display_name: string }
  target_user: { id: number; display_name: string } | null
  case_id: number | null
  case_tracking_code: string | null
  item_id: number | null
  reservation_id: number | null
  report_tracking_code: string | null
  reason: string | null
  created_at: string
}

export type ItemMatch = {
  case: Case
  description: string
  reasons: MatchReason[]
}
