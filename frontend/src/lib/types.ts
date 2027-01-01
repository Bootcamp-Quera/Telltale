export type Role = "passenger" | "agent";
export type User = {
  id: number;
  username: string;
  display_name: string;
  role: Role;
};
export type Trip = {
  id: number;
  origin: string;
  destination: string;
  started_at: string;
  ended_at: string;
  vehicle: Vehicle;
};
export type Vehicle = {
  id: number;
  plate: string;
  model: string;
  color: string;
};
export type Message = {
  id: number;
  sender_type: "passenger" | "assistant" | "agent" | "system";
  client_message_id: string | null;
  reply_to_id?: number | null;
  body: string;
  status: "streaming" | "complete" | "interrupted";
  created_at: string;
};
export type Case = {
  passenger?: { id: number; display_name: string };
  id: number;
  tracking_code: string;
  item_type: ItemType;
  status: "assistant" | "waiting_agent" | "in_progress" | "closed";
  assignee: { id: number; display_name: string } | null;
  trip: Trip;
  created_at: string;
  updated_at: string;
  version: number;
  messages?: Message[];
};
export type Note = {
  id: number;
  author: { id: number; display_name: string };
  client_note_id: string;
  body: string;
  created_at: string;
};
export type Agent = { id: number; display_name: string };

export type ItemType =
  | "headphones"
  | "phone"
  | "bag"
  | "wallet"
  | "keys"
  | "clothing"
  | "other";

export type ItemStatus = "available" | "reserved" | "delivered";
export type ReservationStatus = "active" | "cancelled" | "delivered";
export type MatchReason =
  | "same_vehicle"
  | "close_in_time"
  | "same_item_type"
  | "similar_description";

export type DriverReport = {
  id: number;
  tracking_code: string;
  item_id: number;
  vehicle: Vehicle;
  item_type: ItemType;
  description: string;
  found_location: string;
  found_at: string;
  private_mark: string;
  created_at: string;
};

export type Reservation = {
  id: number;
  item_id: number;
  case_id: number;
  case_tracking_code: string;
  item_tracking_codes: string[];
  status: ReservationStatus;
  created_at: string;
};

export type FoundItem = {
  id: number;
  status: ItemStatus;
  reservation: Reservation | null;
  reports: DriverReport[];
};

export type ItemMatch = {
  case: Case;
  description: string;
  reasons: MatchReason[];
};
