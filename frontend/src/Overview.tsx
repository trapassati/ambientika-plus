import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { gsap } from "gsap";
import { format } from "./i18n";
import { isSlave as isSlaveDevice, useDeviceState, prefersReducedMotion } from "./hooks";
import {
  Icon,
  mdiAirFilter,
  mdiAlert,
  mdiCloudOffOutline,
  mdiPower,
  mdiThermometer,
  mdiWaterPercent,
  mdiWeatherNight,
  mdiWeatherSunny,
} from "./icons";
import type { PanelContext } from "./App";
import type { AmbientikaDevice } from "./types";

const AIR_LEVELS = ["bad", "poor", "medium", "good", "very_good"];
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
  const { hass, t, run } = ctx;
  const state = useDeviceState(hass, device);
  const [confirming, setConfirming] = useState(false);
  const climate = device.entities.climate;
  const room = device.name;
  const place = device.room && device.room !== device.name ? device.room : null;
  const disabled = !state.online || !climate;

  const call = (service: string, data: Record<string, unknown> = {}) =>
    climate ? run(() => hass.callService("climate", service, data, { entity_id: climate })) : undefined;

  const airIndex = state.airQuality ? AIR_LEVELS.indexOf(state.airQuality) : -1;
  const filterBad = state.filterStatus === "bad";
  const isSlave = isSlaveDevice(device);

  return (
    <article className={`ak-card${state.online ? "" : " is-offline"}${state.isOn ? " is-on" : ""}`}>
      <header className="ak-card-header">
        <div>
          <h3 className="ak-card-title">{room}</h3>
          {place && <div className="ak-muted ak-small">{place}</div>}
          <div className="ak-chips">
            <span className={`ak-chip ${state.online ? "is-ok" : "is-muted"}`}>
              {state.online ? (state.isOn ? t.online : t.off) : t.offline}
            </span>
            <span className="ak-chip is-muted" title={isSlave ? t.slave_hint : undefined}>
              {isSlave ? t.slave : t.master} · {format(t.zone, { zone: device.zone_index + 1 })}
            </span>
          </div>
        </div>
        <button
          className={`ak-power${state.isOn ? " is-on" : ""}`}
          disabled={disabled}
          onClick={() => call(state.isOn ? "turn_off" : "turn_on")}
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
          <div className="ak-metrics">
            <Metric icon={mdiThermometer} label={t.temperature} value={state.temperature} unit="°C" digits={1} />
            <Metric icon={mdiWaterPercent} label={t.humidity} value={state.humidity} unit="%" digits={0} />
          </div>

          <div className="ak-row">
            <span className="ak-label">{t.air_quality}</span>
            <div className="ak-air" role="meter" aria-valuemin={0} aria-valuemax={4} aria-valuenow={airIndex}>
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
              <span className="ak-label">
                {t.fan_speed}
                {/* Night and Turbo are chosen by the device, not selectable. */}
                {state.fanMode && !state.fanModes.includes(state.fanMode) &&
                  `: ${t.fan[state.fanMode] ?? state.fanMode}`}
              </span>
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
          {filterBad && <span className="ak-small ak-warning-text">{t.needs_filter}</span>}
          <button
            className={`ak-button is-small${filterBad ? " is-primary" : ""}`}
            disabled={!state.online}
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
            run(
              () =>
                hass.callService("button", "press", {}, { entity_id: device.entities.filter_reset! }),
              format(t.filter_reset_done, { room }),
            );
          }}
        />
      )}
    </article>
  );
}

function Metric({
  icon,
  label,
  value,
  unit,
  digits,
}: {
  icon: string;
  label: string;
  value: number | null;
  unit: string;
  digits: number;
}) {
  return (
    <div className="ak-metric">
      <Icon path={icon} size={20} className="ak-metric-icon" />
      <div>
        <div className="ak-metric-value">
          {value == null ? "—" : <AnimatedNumber value={value} digits={digits} />}
          <span className="ak-metric-unit">{value == null ? "" : unit}</span>
        </div>
        <div className="ak-label">{label}</div>
      </div>
    </div>
  );
}

/** Counts from the previous value to the new one when the reading changes. */
function AnimatedNumber({ value, digits }: { value: number; digits: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const previous = useRef(value);

  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const from = previous.current;
    previous.current = value;
    if (from === value || prefersReducedMotion()) {
      element.textContent = value.toFixed(digits);
      return;
    }
    const counter = { n: from };
    const tween = gsap.to(counter, {
      n: value,
      duration: 0.8,
      ease: "power2.out",
      onUpdate: () => {
        element.textContent = counter.n.toFixed(digits);
      },
    });
    gsap.fromTo(element, { color: "var(--primary-color)" }, { color: "inherit", duration: 1.2 });
    return () => {
      tween.kill();
    };
  }, [value, digits]);

  return <span ref={ref}>{value.toFixed(digits)}</span>;
}

function Segmented({
  options,
  value,
  disabled,
  onChange,
}: {
  options: { value: string; label: string }[];
  value: string | undefined;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const index = options.findIndex((option) => option.value === value);

  // The highlight slides to the selected option.
  useLayoutEffect(() => {
    const container = ref.current;
    if (!container) return;
    const thumb = container.querySelector<HTMLElement>(".ak-seg-thumb");
    const target = container.querySelectorAll<HTMLElement>(".ak-seg-option")[index];
    if (!thumb) return;
    if (!target) {
      gsap.set(thumb, { autoAlpha: 0 });
      return;
    }
    const props = { x: target.offsetLeft, width: target.offsetWidth, autoAlpha: 1 };
    if (prefersReducedMotion()) gsap.set(thumb, props);
    else gsap.to(thumb, { ...props, duration: 0.35, ease: "power3.out" });
  }, [index, options.length]);

  return (
    <div className={`ak-seg${disabled ? " is-disabled" : ""}`} ref={ref} role="radiogroup">
      <span className="ak-seg-thumb" />
      {options.map((option) => (
        <button
          key={option.value}
          role="radio"
          aria-checked={option.value === value}
          className={`ak-seg-option${option.value === value ? " is-active" : ""}`}
          disabled={disabled}
          onClick={() => option.value !== value && onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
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
