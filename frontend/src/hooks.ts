import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { AmbientikaDevice, DevicesResponse, Hass, HassEntity } from "./types";

const POLL_MS = 60_000;

/** Loads the device list from the integration and keeps it fresh. */
export function useDevices(hass: Hass) {
  const [data, setData] = useState<DevicesResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const hassRef = useRef(hass);
  hassRef.current = hass;

  const load = useCallback(async () => {
    try {
      const result = await hassRef.current.callWS<DevicesResponse>({
        type: "ambientika/devices",
      });
      setData(result);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    }
  }, []);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const result = await hassRef.current.callWS<DevicesResponse>({
        type: "ambientika/refresh",
      });
      setData(result);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setRefreshing(false);
    }
  }, []);

  // Reload the metadata whenever one of the device entities changes, so the
  // diagnostics (last status, errors) follow the coordinator.
  const signature = useMemo(() => {
    if (!data) return "";
    return data.devices
      .flatMap((device) => Object.values(device.entities))
      .map((id) => hass.states[id!]?.last_updated ?? "")
      .join("|");
  }, [data, hass.states]);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  useEffect(() => {
    if (signature) load();
  }, [signature, load]);

  return { data, error, refreshing, refresh, reload: load };
}

/** Live values for one device, read from the Home Assistant state machine. */
export function useDeviceState(hass: Hass, device: AmbientikaDevice) {
  const entity = (role: keyof AmbientikaDevice["entities"]): HassEntity | undefined => {
    const id = device.entities[role];
    return id ? hass.states[id] : undefined;
  };

  const climate = entity("climate");
  const unavailable = (e?: HassEntity) =>
    !e || e.state === "unavailable" || e.state === "unknown";

  const number = (value: unknown): number | null => {
    const parsed = typeof value === "number" ? value : parseFloat(String(value));
    return Number.isFinite(parsed) ? parsed : null;
  };

  const temperatureEntity = entity("temperature");
  const humidityEntity = entity("humidity");

  return {
    online: !unavailable(climate) && device.available,
    isOn: climate ? climate.state !== "off" && !unavailable(climate) : false,
    mode: (climate?.attributes.preset_mode as string | undefined) ?? device.status?.operating_mode,
    presetModes: (climate?.attributes.preset_modes as string[] | undefined) ?? [],
    fanMode: climate?.attributes.fan_mode as string | undefined,
    fanModes: (climate?.attributes.fan_modes as string[] | undefined) ?? ["low", "medium", "high"],
    targetHumidity: number(climate?.attributes.humidity),
    temperature: unavailable(temperatureEntity)
      ? number(climate?.attributes.current_temperature)
      : number(temperatureEntity!.state),
    humidity: unavailable(humidityEntity)
      ? number(climate?.attributes.current_humidity)
      : number(humidityEntity!.state),
    airQuality: unavailable(entity("air_quality"))
      ? toSnake(device.status?.air_quality)
      : entity("air_quality")!.state,
    filterStatus: unavailable(entity("filter_status"))
      ? toSnake(device.status?.filters_status)
      : entity("filter_status")!.state,
    humidityAlarm: entity("humidity_alarm")?.state === "on",
    night: entity("night_alarm")?.state === "on",
    dampAir:
      entity("damp_air")?.state === "on"
        ? {
            indoor: number(entity("damp_air")!.attributes.indoor_water),
            outdoor: number(entity("damp_air")!.attributes.outdoor_water),
          }
        : null,
  };
}

/** The cloud says "Slave", "SlaveEqualMaster" or "SlaveOppositeMaster". */
export function isSlave(device: AmbientikaDevice): boolean {
  const role = device.status?.device_role ?? device.role;
  return !!role && role.toLowerCase().startsWith("slave");
}

export function errorMessage(err: unknown): string {
  if (err && typeof err === "object" && "message" in err) {
    return String((err as { message: unknown }).message);
  }
  return String(err);
}

/** Formats a number the way the user's language writes it ("21,5"). */
export function formatNumber(value: number, digits: number, language: string): string {
  return new Intl.NumberFormat(language, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
}

export function prefersReducedMotion(): boolean {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

/** "VeryGood" -> "very_good", matching the sensor states. */
export function toSnake(value: string | null | undefined): string | null {
  if (!value) return null;
  return value.replace(/([a-z])([A-Z])/g, "$1_$2").toLowerCase();
}
