/** Minimal shapes of the Home Assistant frontend objects the panel uses. */

export interface HassEntity {
  entity_id: string;
  state: string;
  attributes: Record<string, any>;
  last_changed: string;
  last_updated: string;
}

export interface HassConnection {
  sendMessagePromise<T>(message: Record<string, unknown>): Promise<T>;
}

export interface Hass {
  states: Record<string, HassEntity>;
  /** The entity registry, as the frontend keeps it. */
  entities?: Record<string, { entity_id: string; device_id?: string; translation_key?: string }>;
  language: string;
  locale?: { language: string };
  themes?: { darkMode?: boolean };
  connection: HassConnection;
  callService(
    domain: string,
    service: string,
    data?: Record<string, unknown>,
    target?: { entity_id: string | string[] },
  ): Promise<unknown>;
  callWS<T>(message: Record<string, unknown>): Promise<T>;
  callApi<T>(method: "GET" | "POST" | "PUT" | "DELETE", path: string, body?: Record<string, unknown>): Promise<T>;
  user?: { id: string; name: string; is_admin: boolean };
}

export type EntityRole =
  | "climate"
  | "temperature"
  | "humidity"
  | "air_quality"
  | "filter_status"
  | "humidity_alarm"
  | "night_alarm"
  | "damp_air"
  | "filter_reset"
  | "filter_reset_status";

export interface DeviceStatus {
  operating_mode: string;
  fan_speed: string;
  humidity_level: string;
  temperature: number;
  humidity: number;
  air_quality: string;
  humidity_alarm: boolean;
  filters_status: string;
  night_alarm: boolean;
  device_role: string;
  last_operating_mode: string;
  packet_type: string;
  device_type: string;
}

export interface AmbientikaDevice {
  serial_number: string;
  device_id: string | null;
  entry_id: string;
  name: string;
  house: string | null;
  room: string | null;
  role: string;
  zone_index: number;
  available: boolean;
  error: string | null;
  last_seen: string | null;
  filter_reset?: string | null;
  filter_reset_state?: "idle" | "running" | "confirmed" | "unconfirmed";
  firmware?: { controller: string | null; radio: string | null; radio_at: string | null };
  status: DeviceStatus | null;
  entities: Partial<Record<EntityRole, string>>;
}

export interface AmbientikaAccount {
  entry_id: string;
  title: string;
  last_update_success: boolean;
  last_update: string | null;
  update_interval: number | null;
  alerts?: AmbientikaAlert[];
  /** The sensors chosen for the damp air protection. */
  outdoor?: Outdoor;
}

export interface Outdoor {
  temperature?: string | null;
  humidity?: string | null;
}

export interface AmbientikaAlert {
  type: "filter" | "offline" | "cloud";
  device: string | null;
  serial_number: string | null;
  since: string;
}

export interface DevicesResponse {
  devices: AmbientikaDevice[];
  accounts: AmbientikaAccount[];
}
