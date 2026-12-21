import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { format } from "./i18n";
import { errorMessage } from "./hooks";
import type { PanelContext } from "./App";
import { ConfirmDialog } from "./Overview";
import type { AmbientikaDevice } from "./types";

/**
 * Schedules are ordinary Home Assistant automations with an id starting
 * with "ambientika_". The panel writes them in a fixed shape so it can read
 * them back; they also show up, and keep working, under Settings > Automations.
 */
const PREFIX = "ambientika_";
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
const FAN_MODES = ["low", "medium", "high"];

export interface Schedule {
  id: string;
  entityId?: string;
  enabled: boolean;
  time: string;
  days: string[];
  devices: string[];
  mode: string;
  fan: string;
  humidity: number | null;
}

type Action = { action: string; target?: { entity_id: string[] }; data?: Record<string, unknown> };

interface AutomationConfig {
  id: string;
  alias: string;
  description?: string;
  mode?: string;
  triggers: { trigger: string; at: string }[];
  conditions: { condition: string; weekday?: string[] }[];
  actions: Action[];
}

export function toAutomation(schedule: Schedule, alias: string, description: string): AutomationConfig {
  const target = { entity_id: schedule.devices };
  const actions: Action[] = [];
  if (schedule.mode === "Off") {
    actions.push({ action: "climate.turn_off", target });
  } else {
    actions.push({ action: "climate.set_preset_mode", target, data: { preset_mode: schedule.mode } });
    if (schedule.fan) actions.push({ action: "climate.set_fan_mode", target, data: { fan_mode: schedule.fan } });
    if (schedule.humidity) actions.push({ action: "climate.set_humidity", target, data: { humidity: schedule.humidity } });
  }
  return {
    id: schedule.id,
    alias,
    description,
    mode: "single",
    triggers: [{ trigger: "time", at: `${schedule.time}:00` }],
    conditions: schedule.days.length && schedule.days.length < 7 ? [{ condition: "time", weekday: schedule.days }] : [],
    actions,
  };
}

export function fromAutomation(config: AutomationConfig, entityId: string | undefined, enabled: boolean): Schedule | null {
  const trigger = (config.triggers ?? (config as any).trigger ?? [])[0];
  const actions: Action[] = config.actions ?? (config as any).action ?? [];
  if (!trigger?.at || !actions.length) return null;
  const devices = ([] as string[]).concat(actions[0].target?.entity_id ?? []);
  const find = (name: string) => actions.find((a) => a.action === name);
  const weekday = (config.conditions ?? (config as any).condition ?? []).find((c: any) => c.weekday)?.weekday;
  return {
    id: config.id,
    entityId,
    enabled,
    time: String(trigger.at).slice(0, 5),
    days: weekday ? ([] as string[]).concat(weekday) : [...DAYS],
    devices,
    mode: find("climate.turn_off") ? "Off" : String(find("climate.set_preset_mode")?.data?.preset_mode ?? "Auto"),
    fan: String(find("climate.set_fan_mode")?.data?.fan_mode ?? ""),
    humidity: Number(find("climate.set_humidity")?.data?.humidity ?? 0) || null,
  };
}

function newSchedule(devices: AmbientikaDevice[]): Schedule {
  return {
    id: `${PREFIX}${Date.now().toString(36)}`,
    enabled: true,
    time: "08:00",
    days: [...DAYS],
    devices: devices.map((d) => d.entities.climate).filter((id): id is string => !!id),
    mode: "Auto",
    fan: "",
    humidity: null,
  };
}

export function SchedulePanel({ ctx, devices }: { ctx: PanelContext; devices: AmbientikaDevice[] }) {
  const { hass, t, notify } = ctx;
  const hassRef = useRef(hass);
  hassRef.current = hass;
  const [schedules, setSchedules] = useState<Schedule[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Schedule | null>(null);
  const [deleting, setDeleting] = useState<Schedule | null>(null);
  const isAdmin = hass.user?.is_admin ?? false;

  // The automation entities that belong to the panel, by their config id.
  const automationEntities = useMemo(
    () =>
      Object.values(hass.states).filter(
        (state) => state.entity_id.startsWith("automation.") && String(state.attributes.id ?? "").startsWith(PREFIX),
      ),
    [hass.states],
  );
  const signature = automationEntities.map((s) => `${s.entity_id}:${s.state}:${s.attributes.id}:${s.attributes.last_triggered}`).join("|");

  const load = useCallback(async () => {
    // Orphaned entities (automation removed from automations.yaml by hand)
    // answer 404: skip them instead of failing the whole list.
    const results = await Promise.allSettled(
      automationEntities
        .filter((state) => state.state !== "unavailable")
        .map(async (state) => {
          const config = await hassRef.current.callApi<AutomationConfig>(
            "GET",
            `config/automation/config/${state.attributes.id}`,
          );
          return fromAutomation(config, state.entity_id, state.state === "on");
        }),
    );
    const failed = results.find((r): r is PromiseRejectedResult => r.status === "rejected");
    setSchedules(
      results
        .map((r) => (r.status === "fulfilled" ? r.value : null))
        .filter((s): s is Schedule => !!s)
        .sort((a, b) => a.time.localeCompare(b.time)),
    );
    setError(failed && results.every((r) => r.status === "rejected") ? errorMessage(failed.reason) : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature]);

  useEffect(() => {
    load();
  }, [load]);

  const deviceName = (entityId: string) =>
    devices.find((d) => d.entities.climate === entityId)?.name ?? hass.states[entityId]?.attributes.friendly_name ?? entityId;

  const summary = (s: Schedule) => {
    const parts = [t.modes[s.mode] ?? s.mode];
    if (s.mode !== "Off" && s.fan) parts.push(t.fan[s.fan]);
    if (s.mode !== "Off" && s.humidity) parts.push(t.humidity_levels[s.humidity]);
    return parts.join(" · ");
  };

  const daysLabel = (s: Schedule) =>
    s.days.length === 7 ? t.every_day : DAYS.filter((d) => s.days.includes(d)).map((d) => t.days_short[d]).join(" ");

  const save = async (s: Schedule) => {
    const alias = `Ambientika ${s.time} · ${summary(s)}`;
    try {
      await hass.callApi("POST", `config/automation/config/${s.id}`, {
        ...toAutomation(s, alias, t.schedule_description),
      } as unknown as Record<string, unknown>);
      setEditing(null);
      notify(t.schedule_saved);
    } catch (err) {
      notify(format(t.action_failed, { error: errorMessage(err) }), "error");
    }
  };

  const remove = async (s: Schedule) => {
    try {
      await hass.callApi("DELETE", `config/automation/config/${s.id}`);
      setSchedules((list) => list?.filter((x) => x.id !== s.id) ?? null);
      notify(t.schedule_deleted);
    } catch (err) {
      notify(format(t.action_failed, { error: errorMessage(err) }), "error");
    }
  };

  const toggle = async (s: Schedule) => {
    if (!s.entityId) return;
    try {
      await hass.callService("automation", s.enabled ? "turn_off" : "turn_on", {}, { entity_id: s.entityId });
    } catch (err) {
      notify(format(t.action_failed, { error: errorMessage(err) }), "error");
    }
  };

  return (
    <div className="ak-schedule">
      <div className="ak-schedule-head">
        <p className="ak-muted">{t.schedule_intro}</p>
        {isAdmin && !editing && (
          <button className="ak-button is-primary" onClick={() => setEditing(newSchedule(devices))}>
            {t.schedule_new}
          </button>
        )}
      </div>

      {!isAdmin && <div className="ak-banner is-info">{t.schedule_admin_only}</div>}
      {error && <div className="ak-banner is-error">{format(t.load_error, { error })}</div>}

      {editing && (
        <ScheduleEditor
          ctx={ctx}
          devices={devices}
          value={editing}
          onCancel={() => setEditing(null)}
          onSave={save}
        />
      )}

      {schedules && schedules.length === 0 && !editing && <div className="ak-empty">{t.schedule_empty}</div>}

      {deleting && (
        <ConfirmDialog
          text={format(t.schedule_delete_confirm, { time: deleting.time })}
          cancel={t.cancel}
          confirm={t.delete}
          onCancel={() => setDeleting(null)}
          onConfirm={() => {
            const target = deleting;
            setDeleting(null);
            remove(target);
          }}
        />
      )}

      <div className="ak-schedule-list">
        {schedules?.map((s) => (
          <article key={s.id} className={`ak-card ak-schedule-item${s.enabled ? "" : " is-disabled"}`}>
            <div className="ak-schedule-time">{s.time}</div>
            <div className="ak-schedule-body">
              <strong>{summary(s)}</strong>
              <span className="ak-muted ak-small">
                {daysLabel(s)} · {s.devices.map(deviceName).join(", ")}
              </span>
            </div>
            {isAdmin && (
              <div className="ak-schedule-actions">
                <label className="ak-switch" title={s.enabled ? t.schedule_disable : t.schedule_enable}>
                  <input type="checkbox" checked={s.enabled} onChange={() => toggle(s)} />
                  <span />
                </label>
                <button className="ak-button is-small" onClick={() => setEditing(s)}>
                  {t.edit}
                </button>
                <button className="ak-button is-small" onClick={() => setDeleting(s)}>
                  {t.delete}
                </button>
              </div>
            )}
          </article>
        ))}
      </div>
    </div>
  );
}

function ScheduleEditor({
  ctx,
  devices,
  value,
  onCancel,
  onSave,
}: {
  ctx: PanelContext;
  devices: AmbientikaDevice[];
  value: Schedule;
  onCancel: () => void;
  onSave: (s: Schedule) => void;
}) {
  const { t, hass } = ctx;
  const [s, setS] = useState<Schedule>(value);
  const set = (patch: Partial<Schedule>) => setS((current) => ({ ...current, ...patch }));
  const presetModes =
    (devices.map((d) => d.entities.climate && hass.states[d.entities.climate]?.attributes.preset_modes).find(Boolean) as
      | string[]
      | undefined) ?? ["Smart", "Auto", "Night", "AwayHome", "Off"];
  const toggleIn = (list: string[], item: string) =>
    list.includes(item) ? list.filter((x) => x !== item) : [...list, item];
  const valid = /^\d\d:\d\d$/.test(s.time) && s.days.length > 0 && s.devices.length > 0;

  return (
    <div className="ak-card ak-schedule-editor">
      <div className="ak-schedule-grid">
        <label className="ak-field">
          <span className="ak-label">{t.schedule_time}</span>
          <input className="ak-select" type="time" value={s.time} onChange={(e) => set({ time: e.target.value })} />
        </label>
        <label className="ak-field">
          <span className="ak-label">{t.mode}</span>
          <select className="ak-select" value={s.mode} onChange={(e) => set({ mode: e.target.value })}>
            {presetModes.map((m) => (
              <option key={m} value={m}>
                {t.modes[m] ?? m}
              </option>
            ))}
          </select>
        </label>
        <label className="ak-field">
          <span className="ak-label">{t.fan_speed}</span>
          <select
            className="ak-select"
            value={s.fan}
            disabled={s.mode === "Off"}
            onChange={(e) => set({ fan: e.target.value })}
          >
            <option value="">{t.unchanged}</option>
            {FAN_MODES.map((f) => (
              <option key={f} value={f}>
                {t.fan[f]}
              </option>
            ))}
          </select>
        </label>
        <label className="ak-field">
          <span className="ak-label">{t.humidity_target}</span>
          <select
            className="ak-select"
            value={s.humidity ?? ""}
            disabled={s.mode === "Off"}
            onChange={(e) => set({ humidity: e.target.value ? Number(e.target.value) : null })}
          >
            <option value="">{t.unchanged}</option>
            {[1, 2, 3].map((h) => (
              <option key={h} value={h}>
                {t.humidity_levels[h]}
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="ak-field">
        <span className="ak-label">{t.schedule_days}</span>
        <div className="ak-chip-row">
          {DAYS.map((d) => (
            <button
              key={d}
              className={`ak-pill${s.days.includes(d) ? " is-active" : ""}`}
              aria-pressed={s.days.includes(d)}
              onClick={() => set({ days: toggleIn(s.days, d) })}
            >
              {t.days_short[d]}
            </button>
          ))}
        </div>
      </div>

      <div className="ak-field">
        <span className="ak-label">{t.devices}</span>
        <div className="ak-chip-row">
          {devices
            .filter((d) => d.entities.climate)
            .map((d) => (
              <button
                key={d.serial_number}
                className={`ak-pill${s.devices.includes(d.entities.climate!) ? " is-active" : ""}`}
                aria-pressed={s.devices.includes(d.entities.climate!)}
                onClick={() => set({ devices: toggleIn(s.devices, d.entities.climate!) })}
              >
                {d.name}
              </button>
            ))}
        </div>
      </div>

      <div className="ak-dialog-actions">
        <button className="ak-button" onClick={onCancel}>
          {t.cancel}
        </button>
        <button className="ak-button is-primary" disabled={!valid} onClick={() => onSave(s)}>
          {t.save}
        </button>
      </div>
    </div>
  );
}
