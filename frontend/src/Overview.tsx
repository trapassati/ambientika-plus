import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { gsap } from "gsap";
import { AIR_LEVELS } from "./chart-data";
import { format } from "./i18n";
import { Fan } from "./Fan";
import { formatNumber, isSlave as isSlaveDevice, useDeviceState, prefersReducedMotion } from "./hooks";
import {
  Icon,
  mdiAirFilter,
  mdiAlert,
  mdiCloudOffOutline,
  mdiPower,
  mdiThermometer,
  mdiWaterOff,
  mdiWaterPercent,
  mdiWeatherNight,
  mdiWeatherSunny,
} from "./icons";
import { Segmented } from "./Segmented";
import type { PanelContext } from "./App";
import type { AmbientikaDevice } from "./types";

const HUMIDITY_LEVELS = [1, 2, 3];

export function Overview({ ctx, devices }: { ctx: PanelContext; devices: AmbientikaDevice[] }) {
  const gridRef = useRef<HTMLDivElement>(null);

  const houses = useMemo(() => {
    const groups = new Map<string, AmbientikaDevice[]>();
    for (const device of devices) {
      const key = device.house ?? "";
      groups.set(key, [...(groups.get(key) ?? []), device]);
    }
    return [...groups.entries()];
  }, [devices]);

  // Cards rise in one after the other on first render.
  useLayoutEffect(() => {
    if (!gridRef.current || prefersReducedMotion()) return;
    const cards = gridRef.current.querySelectorAll(".ak-card");
    gsap.fromTo(
      cards,
      { autoAlpha: 0, y: 16 },
      { autoAlpha: 1, y: 0, duration: 0.45, ease: "power3.out", stagger: 0.06 },
    );
  }, []);

  return (
    <div ref={gridRef}>
      <BulkBar ctx={ctx} devices={devices} />
      {houses.map(([house, group]) => (
        <section key={house} className="ak-section">
          {houses.length > 1 && house && <h2 className="ak-section-title">{house}</h2>}
          <div className="ak-grid">
            {group.map((device) => (
              <DeviceCard key={device.serial_number} ctx={ctx} device={device} />
            ))}
          </div>
        </section>
      ))}
      <p className="ak-muted ak-small ak-note">{ctx.t.cloud_note}</p>
    </div>
  );
}

function BulkBar({ ctx, devices }: { ctx: PanelContext; devices: AmbientikaDevice[] }) {
  const { hass, t, run } = ctx;
  const targets = devices
    .map((device) => device.entities.climate)
    .filter((id): id is string => !!id && !!hass.states[id] && hass.states[id].state !== "unavailable");
  const presetModes = (targets[0] && (hass.states[targets[0]].attributes.preset_modes as string[])) || [];
  const [mode, setMode] = useState("");

  if (devices.length < 2) return null;

  const apply = (service: string, data: Record<string, unknown> = {}) =>
    run(
      () => hass.callService("climate", service, data, { entity_id: targets }),
      format(t.bulk_done, { count: targets.length }),
    );

  return (
    <div className="ak-bulk">
      <div className="ak-bulk-label">
        <strong>{t.all_devices}</strong>
        <span className="ak-muted ak-small">{t.bulk_hint}</span>
      </div>
      <div className="ak-bulk-actions">
        <select
          className="ak-select"
          value={mode}
          onChange={(event) => setMode(event.target.value)}
          aria-label={t.mode}
          disabled={!targets.length}
        >
          <option value="">{t.mode}…</option>
          {presetModes
            .filter((name) => name !== "Off")
            .map((name) => (
              <option key={name} value={name}>
                {t.modes[name] ?? name}
              </option>
            ))}
        </select>
        <button
          className="ak-button is-primary"
          disabled={!mode || !targets.length}
          onClick={() => apply("set_preset_mode", { preset_mode: mode })}
        >
          {t.apply_to_all}
        </button>
        <button className="ak-button" disabled={!targets.length} onClick={() => apply("turn_on")}>
          {t.turn_on}
        </button>
        <button className="ak-button" disabled={!targets.length} onClick={() => apply("turn_off")}>
          {t.turn_off}
        </button>
      </div>
    </div>
  );
}

export function DeviceCard({
  ctx,
  device,
  showControls = true,
}: {
  ctx: PanelContext;
  device: AmbientikaDevice;
  showControls?: boolean;
}) {
  const { hass, t, run, notify } = ctx;
  const state = useDeviceState(hass, device);
  const [confirming, setConfirming] = useState(false);
  const [resetting, setResetting] = useState(false);
  const airRef = useRef<HTMLDivElement>(null);
  const climate = device.entities.climate;
  const room = device.name;
  const place = device.room && device.room !== device.name ? device.room : null;
  const disabled = !state.online || !climate;

  const call = (service: string, data: Record<string, unknown> = {}) =>
    climate ? run(() => hass.callService("climate", service, data, { entity_id: climate })) : undefined;

  const airIndex = state.airQuality ? AIR_LEVELS.indexOf(state.airQuality) : -1;
  const filterBad = state.filterStatus === "bad";
  const filterChecking = resetting || device.filter_reset_state === "running";
  const isSlave = isSlaveDevice(device);
  const language = hass.locale?.language ?? hass.language;
  const speed = state.isOn ? (state.fanMode ? t.fan[state.fanMode] ?? state.fanMode : "—") : t.off;

  // The air quality bar fills up step by step when the level changes.
  useLayoutEffect(() => {
    if (!airRef.current || prefersReducedMotion()) return;
    const tween = gsap.fromTo(
      airRef.current.querySelectorAll(".is-filled"),
      { scaleX: 0 },
      { scaleX: 1, duration: 0.35, ease: "power2.out", stagger: 0.07, clearProps: "transform" },
    );
    return () => {
      tween.revert();
    };
  }, [airIndex, state.online]);

  return (
    <article className={`ak-card ak-device${state.online ? "" : " is-offline"}${state.isOn ? " is-on" : ""}`}>
      <header className="ak-card-header">
        <div>
          <h3 className="ak-card-title">{room}</h3>
          <div className="ak-card-subtitle" title={isSlave ? t.slave_hint : undefined}>
            {[place, isSlave ? t.slave : t.master, format(t.zone, { zone: device.zone_index + 1 })]
              .filter(Boolean)
              .join(" · ")}
          </div>
        </div>
        <button
          className={`ak-power${state.isOn ? " is-on" : ""}`}
          disabled={disabled}
          onClick={(event) => {
            press(event.currentTarget);
            call(state.isOn ? "turn_off" : "turn_on");
          }}
          aria-label={state.isOn ? t.turn_off : t.turn_on}
          title={state.isOn ? t.turn_off : t.turn_on}
        >
          <Icon path={mdiPower} />
        </button>
      </header>

      {!state.online ? (
        <div className="ak-offline">
          <Icon path={mdiCloudOffOutline} size={32} />
          <span>{device.error === "missing_status" ? t.error_missing_status : t.offline}</span>
        </div>
      ) : (
        <>
          <div className="ak-hero">
            <div className="ak-hero-fan">
              <Fan on={state.isOn} speed={state.fanMode} label={`${t.fan_speed}: ${speed}`} />
              <span className="ak-hero-speed">{speed}</span>
            </div>
            <div className="ak-metrics">
              <Metric kind="temp" label={t.temperature} value={state.temperature} unit="°C" digits={1} language={language} />
              <Metric kind="hum" label={t.humidity} value={state.humidity} unit="%" digits={0} language={language} />
            </div>
          </div>

          <div className="ak-row">
            <span className="ak-label">{t.air_quality}</span>
            <div className="ak-air" ref={airRef} role="meter" aria-valuemin={0} aria-valuemax={4} aria-valuenow={airIndex}>
              {AIR_LEVELS.map((level, index) => (
                <span
                  key={level}
                  className={`ak-air-step level-${index}${index <= airIndex ? " is-filled" : ""}`}
                />
              ))}
            </div>
            <span className="ak-value">{state.airQuality ? t.air[state.airQuality] ?? state.airQuality : "—"}</span>
          </div>

          <div className="ak-flags">
            {state.dampAir && (
              <span
                className="ak-flag is-info"
                title={format(t.damp_hint, {
                  indoor: state.dampAir.indoor == null ? "—" : formatNumber(state.dampAir.indoor, 1, language),
                  outdoor: state.dampAir.outdoor == null ? "—" : formatNumber(state.dampAir.outdoor, 1, language),
                })}
              >
                <Icon path={mdiWaterOff} size={16} /> {state.isOn ? t.damp_reduced : t.damp_stopped}
              </span>
            )}
            {state.humidityAlarm && (
              <span className="ak-flag is-warning">
                <Icon path={mdiAlert} size={16} /> {t.humidity_alarm}
              </span>
            )}
            <span className="ak-flag">
              <Icon path={state.night ? mdiWeatherNight : mdiWeatherSunny} size={16} />
              {state.night ? t.night : t.day}
            </span>
            <span className={`ak-flag${filterBad ? " is-warning" : ""}`}>
              <Icon path={mdiAirFilter} size={16} />
              {t.filter}: {state.filterStatus ? t.filter_states[state.filterStatus] ?? state.filterStatus : "—"}
            </span>
          </div>

          {showControls && <div className="ak-controls">
            <label className="ak-field">
              <span className="ak-label">{t.mode}</span>
              <select
                className="ak-select"
                value={state.mode ?? ""}
                disabled={disabled}
                onChange={(event) => call("set_preset_mode", { preset_mode: event.target.value })}
              >
                {state.presetModes.map((name) => (
                  <option key={name} value={name}>
                    {t.modes[name] ?? name}
                  </option>
                ))}
              </select>
            </label>

            <div className="ak-field">
              <span className="ak-label">{t.fan_speed}</span>
              <Segmented
                options={state.fanModes.map((name) => ({ value: name, label: t.fan[name] ?? name }))}
                value={state.fanMode}
                disabled={disabled || !state.isOn}
                onChange={(value) => call("set_fan_mode", { fan_mode: value })}
              />
            </div>

            <div className="ak-field">
              <span className="ak-label">{t.humidity_target}</span>
              <Segmented
                options={HUMIDITY_LEVELS.map((level) => ({
                  value: String(level),
                  label: t.humidity_levels[level],
                }))}
                value={state.targetHumidity != null ? String(state.targetHumidity) : undefined}
                disabled={disabled || !state.isOn}
                onChange={(value) => call("set_humidity", { humidity: Number(value) })}
              />
            </div>
          </div>}
        </>
      )}

      {showControls && device.entities.filter_reset && (
        <footer className="ak-card-footer">
          {filterChecking ? (
            <span className="ak-small ak-muted" role="status">{t.filter_checking}</span>
          ) : device.filter_reset_state === "unconfirmed" && state.filterStatus !== "good" ? (
            <span className="ak-small ak-warning-text">
              {format(t.filter_reset_unconfirmed, { device: room })}
            </span>
          ) : (
            filterBad && <span className="ak-small ak-warning-text">{t.needs_filter}</span>
          )}
          <button
            className={`ak-button is-small${filterBad ? " is-primary" : ""}`}
            disabled={!state.online || filterChecking}
            onClick={() => setConfirming(true)}
          >
            {t.reset_filter}
          </button>
        </footer>
      )}

      {confirming && (
        <ConfirmDialog
          text={format(t.reset_filter_confirm, { room })}
          cancel={t.cancel}
          confirm={t.confirm}
          onCancel={() => setConfirming(false)}
          onConfirm={() => {
            setConfirming(false);
            setResetting(true);
            // Answers once the device has confirmed the reset, or after about half a minute.
            run(async () => {
              try {
                await hass.callService("button", "press", {}, { entity_id: device.entities.filter_reset! });
              } catch (err) {
                if ((err as { translation_key?: string })?.translation_key !== "filter_reset_unconfirmed") throw err;
                notify(format(t.filter_reset_unconfirmed, { device: room }), "error");
                return;
              }
              notify(format(t.filter_reset_confirmed, { room }));
            }).finally(() => setResetting(false));
          }}
        />
      )}
    </article>
  );
}

/** A short squeeze that answers the press before the cloud does. */
function press(element: HTMLElement) {
  if (prefersReducedMotion()) return;
  gsap.fromTo(element, { scale: 0.86 }, { scale: 1, duration: 0.6, ease: "elastic.out(1, 0.5)", clearProps: "transform" });
}

function Metric({
  kind,
  label,
  value,
  unit,
  digits,
  language,
}: {
  kind: "temp" | "hum";
  label: string;
  value: number | null;
  unit: string;
  digits: number;
  language: string;
}) {
  return (
    <div className="ak-metric">
      <div className="ak-metric-label">
        <Icon path={kind === "temp" ? mdiThermometer : mdiWaterPercent} size={18} className={`is-${kind}`} />
        {label}
      </div>
      <div className="ak-metric-value">
        {value == null ? "—" : <AnimatedNumber value={value} digits={digits} language={language} />}
        <span className="ak-metric-unit">{value == null ? "" : unit}</span>
      </div>
    </div>
  );
}

/** Counts from the previous value to the new one when the reading changes. */
function AnimatedNumber({ value, digits, language }: { value: number; digits: number; language: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const previous = useRef(value);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const from = previous.current;
    previous.current = value;
    if (from === value || prefersReducedMotion()) {
      element.textContent = formatNumber(value, digits, language);
      return;
    }
    const counter = { n: from };
    const tween = gsap.to(counter, {
      n: value,
      duration: 0.8,
      ease: "power2.out",
      onUpdate: () => {
        element.textContent = formatNumber(counter.n, digits, language);
      },
    });
    return () => {
      tween.kill();
    };
  }, [value, digits, language]);

  return <span ref={ref}>{formatNumber(value, digits, language)}</span>;
}

export function ConfirmDialog({
  text,
  cancel,
  confirm,
  onCancel,
  onConfirm,
}: {
  text: string;
  cancel: string;
  confirm: string;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (!ref.current || prefersReducedMotion()) return;
    gsap.fromTo(ref.current, { scale: 0.94, autoAlpha: 0 }, { scale: 1, autoAlpha: 1, duration: 0.25, ease: "back.out(1.6)" });
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onCancel();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onCancel]);

  return (
    <div className="ak-scrim" onClick={onCancel}>
      <div className="ak-dialog" role="alertdialog" aria-modal="true" ref={ref} onClick={(e) => e.stopPropagation()}>
        <p>{text}</p>
        <div className="ak-dialog-actions">
          <button className="ak-button" onClick={onCancel} autoFocus>
            {cancel}
          </button>
          <button className="ak-button is-danger" onClick={onConfirm}>
            {confirm}
          </button>
        </div>
      </div>
    </div>
  );
}
