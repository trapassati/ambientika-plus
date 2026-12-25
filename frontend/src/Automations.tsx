import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { format } from "./i18n";
import { errorMessage } from "./hooks";
import type { PanelContext } from "./App";
import {
  FIELDS,
  KINDS,
  installBlueprint,
  isOutdated,
  kindOf,
  listBlueprints,
  ownPath,
  type Field,
  type Installed,
  type Kind,
} from "./blueprints";
import { ConfirmDialog } from "./Overview";
import type { AmbientikaDevice, Hass, Outdoor } from "./types";

type Value = string | number | string[];
type Inputs = Record<string, Value | undefined>;

interface AutomationConfig {
  id?: string;
  alias: string;
  description?: string;
  use_blueprint: { path: string; input?: Inputs };
}

interface Automation {
  entityId?: string;
  kind: Kind;
  /** Missing for automations that are not in the editor's file. */
  config?: AutomationConfig;
}

interface Pending {
  text: string;
  confirm: string;
  action: () => void;
}

/** Ids starting with this belong to the panel (see Schedule.tsx). */
const PREFIX = "ambientika_";

const list = (value: Value | undefined): string[] =>
  value === undefined || value === "" ? [] : Array.isArray(value) ? value : [String(value)];

const friendlyName = (hass: Hass, entityId: string): string =>
  hass.states[entityId]?.attributes.friendly_name ?? entityId;

/** Whether the sensor belongs to one of the units. */
function isOwnSensor(hass: Hass, sensor: string | undefined, units: (string | undefined)[]): boolean {
  const deviceId = sensor && hass.entities?.[sensor]?.device_id;
  return !!deviceId && units.some((unit) => unit && hass.entities?.[unit]?.device_id === deviceId);
}

/** The 30 minute average humidity of a unit, steadier than its plain reading. */
function averageHumidity(hass: Hass, unit: string | undefined): string | undefined {
  const deviceId = unit && hass.entities?.[unit]?.device_id;
  if (!deviceId) return undefined;
  return Object.values(hass.entities!).find(
    (entity) => entity.device_id === deviceId && entity.translation_key === "humidity_avg",
  )?.entity_id;
}

/** The temperature measured by the same device, for a room sensor. */
function temperatureBeside(hass: Hass, sensor: string | undefined): string | undefined {
  const deviceId = sensor && hass.entities?.[sensor]?.device_id;
  if (!deviceId) return undefined;
  const found = Object.values(hass.entities!)
    .filter(
      (entity) =>
        entity.device_id === deviceId && hass.states[entity.entity_id]?.attributes.device_class === "temperature",
    )
    .map((entity) => entity.entity_id);
  return found.length === 1 ? found[0] : undefined;
}

const hasUnits = (kind: Kind): boolean => FIELDS[kind].some((field) => field.type === "units");

/** The notifications of the blueprints are in English: use the user's language. */
const notices = (kind: Kind, texts: Record<string, string>): Inputs =>
  Object.fromEntries(FIELDS[kind].filter((f) => f.type === "text").map((f) => [f.key, texts[f.key]]));

function newInputs(hass: Hass, kind: Kind, units: string[], texts: Record<string, string>, outdoor?: Outdoor): Inputs {
  const inputs: Inputs = {};
  for (const field of FIELDS[kind]) inputs[field.key] = field.default;
  Object.assign(inputs, notices(kind, texts));
  if (hasUnits(kind)) inputs.units = units.length === 1 ? units : [];
  if (kind === "open_windows") {
    inputs.outdoor_temperature = outdoor?.temperature ?? undefined;
    inputs.outdoor_humidity = outdoor?.humidity ?? undefined;
  }
  if (kind === "dry_room") inputs.humidity_sensor = averageHumidity(hass, list(inputs.units)[0]);
  return inputs;
}

export function AutomationsPanel({
  ctx,
  devices,
  outdoor,
}: {
  ctx: PanelContext;
  devices: AmbientikaDevice[];
  /** The sensors of the damp air protection. */
  outdoor?: Outdoor;
}) {
  const { hass, t, notify } = ctx;
  const hassRef = useRef(hass);
  hassRef.current = hass;
  const [installed, setInstalled] = useState<Installed>({});
  const [automations, setAutomations] = useState<Automation[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Automation | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [busy, setBusy] = useState(false);
  const isAdmin = hass.user?.is_admin ?? false;

  const units = devices.map((d) => d.entities.climate).filter((id): id is string => !!id);

  // Look again when an automation is added, removed or renamed.
  const signature = useMemo(
    () =>
      Object.values(hass.states)
        .filter((state) => state.entity_id.startsWith("automation."))
        .map((state) => `${state.entity_id}:${state.attributes.friendly_name}`)
        .join("|"),
    [hass.states],
  );

  const latest = useRef(0);
  const load = useCallback(async () => {
    const run = ++latest.current;
    try {
      const found = await listBlueprints(hassRef.current);
      const perPath = await Promise.all(
        Object.keys(found).map(async (path) => {
          const kind = kindOf(path);
          if (!kind) return [];
          const related = await hassRef.current.callWS<{ automation?: string[] }>({
            type: "search/related",
            item_type: "automation_blueprint",
            item_id: path,
          });
          return Promise.all(
            (related.automation ?? []).map(async (entityId): Promise<Automation> => {
              const id = hassRef.current.states[entityId]?.attributes.id;
              const config = id
                ? await hassRef.current
                    .callApi<AutomationConfig>("GET", `config/automation/config/${id}`)
                    .catch(() => undefined)
                : undefined;
              return { entityId, kind, config: config && { ...config, id: String(id) } };
            }),
          );
        }),
      );
      if (run !== latest.current) return;
      setInstalled(found);
      setAutomations(perPath.flat().sort((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind)));
      setError(null);
    } catch (err) {
      if (run === latest.current) setError(errorMessage(err));
    }
  }, []);

  useEffect(() => {
    if (isAdmin) load();
  }, [isAdmin, load, signature]);

  const name = (a: Automation) => (a.entityId ? friendlyName(hass, a.entityId) : t.auto.names[a.kind]);
  const isRunning = (a: Automation) => !!a.entityId && Number(hass.states[a.entityId]?.attributes.current ?? 0) > 0;

  /** Stopping an automation halfway can leave the units in its mode: ask. */
  const askIfRunning = (running: boolean, confirm: string, action: () => void) =>
    running ? setPending({ text: t.auto.running, confirm, action }) : action();

  const attempt = async (action: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    try {
      await action();
      if (done) notify(done);
    } catch (err) {
      notify(format(t.action_failed, { error: errorMessage(err) }), "error");
    } finally {
      setBusy(false);
      load();
    }
  };

  const save = (automation: Automation, inputs: Inputs) =>
    attempt(async () => {
      const { kind, config } = automation;
      const path = config?.use_blueprint.path ?? ownPath(kind);
      if (path === ownPath(kind)) await installBlueprint(hass, await listBlueprints(hass), kind);
      const id = config?.id ?? `${PREFIX}${Date.now().toString(36)}`;
      const input = Object.fromEntries(
        Object.entries(inputs).filter(([, value]) => value !== undefined && value !== "" && !(Array.isArray(value) && !value.length)),
      );
      const unitNames = list(inputs.units).map((unit) => devices.find((d) => d.entities.climate === unit)?.name ?? unit);
      const subject = hasUnits(kind) ? unitNames.join(", ") : friendlyName(hass, list(inputs.humidity_sensor)[0]);
      const own = id.startsWith(PREFIX);
      await hass.callApi("POST", `config/automation/config/${id}`, {
        ...config,
        id,
        // An automation made elsewhere keeps the name its owner gave it.
        alias: own ? `Ambientika · ${t.auto.names[kind]} · ${subject}` : config!.alias,
        description: config?.description ?? t.schedule_description,
        use_blueprint: { path, input },
      });
      setEditing(null);
    }, t.auto.saved);

  const remove = (a: Automation) =>
    attempt(() => hass.callApi("DELETE", `config/automation/config/${a.config!.id}`), t.auto.deleted);

  const toggle = (a: Automation, on: boolean) => {
    const run = () =>
      attempt(() => hass.callService("automation", on ? "turn_off" : "turn_on", {}, { entity_id: a.entityId! }));
    askIfRunning(on && isRunning(a), t.schedule_disable, run);
  };

  const outdated = KINDS.filter((kind) => isOutdated(installed, kind));
  const update = () =>
    askIfRunning(
      !!automations?.some((a) => outdated.includes(a.kind) && isRunning(a)),
      t.auto.update,
      () =>
        attempt(async () => {
          for (const kind of outdated) await installBlueprint(hass, installed, kind);
        }, t.auto.updated),
    );

  const summary = (a: Automation): string => {
    const input = a.config?.use_blueprint.input;
    if (!input) return t.auto.elsewhere;
    const value = (key: string) => input[key] ?? FIELDS[a.kind].find((f) => f.key === key)?.default ?? "";
    const time = (key: string) => String(value(key)).slice(0, 5);
    const parts: string[] = [];
    if (a.kind === "dry_room") {
      parts.push(`${time("day_start")}–${time("day_end")}`, `> ${value("start_above")}%`, t.modes[String(value("dry_mode"))]);
    } else if (a.kind === "night_mode") {
      const entity = list(input.night_entity)[0];
      parts.push(entity ? friendlyName(hass, entity) : `${time("night_start")}–${time("night_end")}`);
    } else if (a.kind === "after_shower") {
      const reference = list(input.reference_sensor)[0];
      parts.push(
        reference ? `> ${friendlyName(hass, reference)} + ${value("margin")}%` : `> ${value("threshold")}%`,
        t.modes[String(value("boost_mode"))],
      );
    } else if (a.kind === "open_windows") {
      parts.push(
        friendlyName(hass, list(input.humidity_sensor)[0]),
        `> ${value("humidity_above")}%`,
        list(input.co2_sensor).length ? `> ${value("co2_above")} ppm` : "",
      );
    } else {
      parts.push(list(input.windows).map((id) => friendlyName(hass, id)).join(", "));
    }
    parts.push(
      list(input.units)
        .map((unit) => devices.find((d) => d.entities.climate === unit)?.name ?? friendlyName(hass, unit))
        .join(", "),
    );
    return parts.filter(Boolean).join(" · ");
  };

  if (!isAdmin) return <div className="ak-banner is-info">{t.auto.admin_only}</div>;

  return (
    <div className="ak-schedule">
      <p className="ak-muted ak-automations-intro">{t.auto.intro}</p>

      {error && <div className="ak-banner is-error">{format(t.action_failed, { error })}</div>}

      {outdated.length > 0 && (
        <div className="ak-banner is-info ak-automations-update">
          <span>{t.auto.outdated}</span>
          <button className="ak-button is-small" disabled={busy} onClick={update}>
            {t.auto.update}
          </button>
        </div>
      )}

      {pending && (
        <ConfirmDialog
          text={pending.text}
          cancel={t.cancel}
          confirm={pending.confirm}
          onCancel={() => setPending(null)}
          onConfirm={() => {
            setPending(null);
            pending.action();
          }}
        />
      )}

      {editing && (
        <AutomationEditor
          key={editing.entityId ?? editing.kind}
          ctx={ctx}
          devices={devices}
          kind={editing.kind}
          value={editing.config?.use_blueprint.input}
          initial={() => newInputs(hass, editing.kind, units, t.auto.notices, outdoor)}
          busy={busy}
          onCancel={() => setEditing(null)}
          onSave={(inputs) => askIfRunning(isRunning(editing), t.save, () => save(editing, inputs))}
        />
      )}

      {!!automations?.length && (
        <div className="ak-schedule-list">
          {automations.map((a) => {
            const on = hass.states[a.entityId!]?.state === "on";
            return (
              <article key={a.entityId} className={`ak-card ak-schedule-item${on ? "" : " is-disabled"}`}>
                <div className="ak-schedule-body">
                  <strong>{a.config?.id?.startsWith(PREFIX) ? t.auto.names[a.kind] : name(a)}</strong>
                  <span className="ak-muted ak-small">{summary(a)}</span>
                  {isRunning(a) && <span className="ak-small ak-automation-running">{t.auto.active}</span>}
                </div>
                <div className="ak-schedule-actions">
                  <label className="ak-switch" title={on ? t.schedule_disable : t.schedule_enable}>
                    <input type="checkbox" checked={on} disabled={busy} onChange={() => toggle(a, on)} />
                    <span />
                  </label>
                  {a.config && (
                    <>
                      <button className="ak-button is-small" onClick={() => setEditing(a)}>
                        {t.edit}
                      </button>
                      <button
                        className="ak-button is-small"
                        disabled={busy}
                        onClick={() =>
                          setPending({
                            text: [format(t.auto.delete_confirm, { name: name(a) }), isRunning(a) && t.auto.running]
                              .filter(Boolean)
                              .join(" "),
                            confirm: t.delete,
                            action: () => {
                              if (editing?.entityId === a.entityId) setEditing(null);
                              remove(a);
                            },
                          })
                        }
                      >
                        {t.delete}
                      </button>
                    </>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {!editing && automations && (
        <section>
          <h2 className="ak-section-title">{t.auto.add}</h2>
          <div className="ak-grid">
            {KINDS.map((kind) => (
              <article key={kind} className="ak-card ak-automation-kind">
                <strong>{t.auto.names[kind]}</strong>
                <p className="ak-muted ak-small">{t.auto.texts[kind]}</p>
                <button className="ak-button is-small" onClick={() => setEditing({ kind })}>
                  {t.auto.set_up}
                </button>
              </article>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function AutomationEditor({
  ctx,
  devices,
  kind,
  value,
  initial,
  busy,
  onCancel,
  onSave,
}: {
  ctx: PanelContext;
  devices: AmbientikaDevice[];
  kind: Kind;
  value?: Inputs;
  initial: () => Inputs;
  busy: boolean;
  onCancel: () => void;
  onSave: (inputs: Inputs) => void;
}) {
  const { t, hass } = ctx;
  const ref = useRef<HTMLDivElement>(null);
  const [inputs, setInputs] = useState<Inputs>(() => {
    if (!value) return initial();
    const defaults = Object.fromEntries(FIELDS[kind].map((f) => [f.key, f.default]));
    return { ...defaults, ...notices(kind, t.auto.notices), ...value };
  });
  const set = (key: string, next: Value | undefined) =>
    setInputs((current) => {
      const result: Inputs = { ...current, [key]: next };
      // Most room sensors measure the temperature too: fill it in.
      for (const [humidity, temperature] of [
        ["humidity_sensor", "temperature_sensor"],
        ["outdoor_humidity", "outdoor_temperature"],
      ]) {
        const before = list(current[temperature])[0];
        if (key !== humidity || !FIELDS[kind].some((f) => f.key === temperature)) continue;
        if (!before || before === temperatureBeside(hass, list(current[humidity])[0])) {
          result[temperature] = temperatureBeside(hass, list(next)[0]);
        }
      }
      return result;
    });

  useEffect(() => {
    ref.current?.scrollIntoView({ block: "nearest" });
  }, []);

  const toggleUnit = (unit: string) =>
    setInputs((current) => {
      const before = list(current.units);
      const next = before.includes(unit) ? before.filter((x) => x !== unit) : [...before, unit];
      const result: Inputs = { ...current, units: next };
      // Follow the unit with its own sensor, until another one is chosen.
      const sensor = list(current.humidity_sensor)[0];
      if (kind === "dry_room" && (!sensor || sensor === averageHumidity(hass, before[0]))) {
        result.humidity_sensor = averageHumidity(hass, next[0]);
      }
      return result;
    });

  const isValid = (field: Field): boolean => {
    const current = inputs[field.key];
    if (field.type === "number") {
      return typeof current === "number" && current >= field.min! && current <= field.max!;
    }
    return !!field.optional || list(current).length > 0;
  };
  const wrongOrder = kind === "dry_room" && Number(inputs.stop_at) >= Number(inputs.start_above);
  const valid = FIELDS[kind].every(isValid) && !wrongOrder;

  /** The entities a field accepts; what is already chosen always stays. */
  const candidates = (field: Field): string[] => {
    const chosen = list(inputs[field.key]);
    const found = Object.values(hass.states)
      .filter(
        ({ entity_id, attributes }) =>
          field.domains!.includes(entity_id.split(".")[0]) &&
          (!field.classes || field.classes.includes(attributes.device_class)),
      )
      .map((state) => state.entity_id);
    return [...new Set([...chosen, ...found])].sort((a, b) => friendlyName(hass, a).localeCompare(friendlyName(hass, b)));
  };

  const label = (field: Field): string => {
    if (field.type === "units") return t.devices;
    if (field.type === "fan") return t.fan_speed;
    if (field.key === "dry_mode" || field.key === "boost_mode") return t.mode;
    const text = t.auto.fields[field.key];
    return field.unit ? `${text} (${field.unit})` : text;
  };

  const control = (field: Field) => {
    const current = inputs[field.key];
    switch (field.type) {
      case "units":
        return null;
      case "entity":
        return (
          <select className="ak-select" value={list(current)[0] ?? ""} onChange={(e) => set(field.key, e.target.value)}>
            <option value="">{field.optional ? t.none : t.auto.choose}</option>
            {candidates(field).map((id) => (
              <option key={id} value={id}>
                {friendlyName(hass, id)}
              </option>
            ))}
          </select>
        );
      case "entities": {
        const chosen = list(current);
        return (
          <>
            <select className="ak-select" value="" onChange={(e) => set(field.key, [...chosen, e.target.value])}>
              <option value="">{t.auto.choose}</option>
              {candidates(field)
                .filter((id) => !chosen.includes(id))
                .map((id) => (
                  <option key={id} value={id}>
                    {friendlyName(hass, id)}
                  </option>
                ))}
            </select>
            {chosen.length > 0 && (
              <div className="ak-chip-row">
                {chosen.map((id) => (
                  <button
                    key={id}
                    className="ak-pill is-active"
                    aria-label={`${t.delete}: ${friendlyName(hass, id)}`}
                    onClick={() => set(field.key, chosen.filter((x) => x !== id))}
                  >
                    {friendlyName(hass, id)} ✕
                  </button>
                ))}
              </div>
            )}
          </>
        );
      }
      case "time":
        return (
          <input
            className="ak-select"
            type="time"
            value={String(current ?? "").slice(0, 5)}
            onChange={(e) => set(field.key, e.target.value && `${e.target.value}:00`)}
          />
        );
      case "number":
        return (
          <input
            className="ak-select"
            type="number"
            min={field.min}
            max={field.max}
            aria-invalid={!isValid(field)}
            value={typeof current === "number" ? current : ""}
            onChange={(e) => set(field.key, e.target.value === "" ? undefined : Number(e.target.value))}
          />
        );
      case "text":
        return (
          <textarea
            className="ak-select ak-textarea"
            rows={4}
            value={String(current ?? "")}
            onChange={(e) => set(field.key, e.target.value)}
          />
        );
      default: {
        const names = field.type === "fan" ? t.fan : t.modes;
        const options = field.options!.includes(String(current)) ? field.options! : [String(current), ...field.options!];
        return (
          <select
            className="ak-select"
            value={String(current)}
            // The unit sets its own speed for the timed extraction.
            disabled={field.key === "boost_fan" && inputs.boost_mode === "TimedExpulsion"}
            onChange={(e) => set(field.key, e.target.value)}
          >
            {options.map((option) => (
              <option key={option} value={option}>
                {names[option] ?? option}
              </option>
            ))}
          </select>
        );
      }
    }
  };

  const grid = (fields: Field[]) => (
    <div className="ak-automation-grid">
      {fields.map((field) =>
        field.type === "entities" ? (
          <div key={field.key} className="ak-field">
            <span className="ak-label">{label(field)}</span>
            {control(field)}
          </div>
        ) : (
          <label key={field.key} className={`ak-field${field.type === "text" ? " is-wide" : ""}`}>
            <span className="ak-label">{label(field)}</span>
            {control(field)}
          </label>
        ),
      )}
    </div>
  );

  const main = FIELDS[kind].filter((f) => f.type !== "units" && !f.more);
  const more = FIELDS[kind].filter((f) => f.more);
  const extracts = [inputs.dry_mode, inputs.boost_mode].some((mode) => mode === "Expulsion" || mode === "TimedExpulsion");

  return (
    <div className="ak-card ak-schedule-editor" ref={ref}>
      <div>
        <strong>{t.auto.names[kind]}</strong>
        <p className="ak-muted ak-small ak-automation-text">{t.auto.texts[kind]}</p>
      </div>
      {hasUnits(kind) && (
        <div className="ak-field">
          <span className="ak-label">{t.devices}</span>
          <div className="ak-chip-row">
            {devices
              .filter((d) => d.entities.climate)
              .map((d) => {
                const active = list(inputs.units).includes(d.entities.climate!);
                return (
                  <button
                    key={d.serial_number}
                    className={`ak-pill${active ? " is-active" : ""}`}
                    aria-pressed={active}
                    onClick={() => toggleUnit(d.entities.climate!)}
                  >
                    {d.name}
                  </button>
                );
              })}
          </div>
        </div>
      )}

      {grid(main)}
      {wrongOrder && <div className="ak-small ak-warning-text">{t.auto.wrong_order}</div>}
      {kind === "dry_room" && isOwnSensor(hass, list(inputs.humidity_sensor)[0], devices.map((d) => d.entities.climate)) && (
        <div className="ak-muted ak-small">{t.auto.own_sensor_note}</div>
      )}
      {extracts && <div className="ak-muted ak-small">{t.auto.extraction_note}</div>}

      {more.length > 0 && (
        <details className="ak-automation-more">
          <summary>{t.auto.more}</summary>
          {grid(more)}
        </details>
      )}

      <div className="ak-dialog-actions">
        <button className="ak-button" onClick={onCancel}>
          {t.cancel}
        </button>
        <button className="ak-button is-primary" disabled={!valid || busy} onClick={() => onSave(inputs)}>
          {t.save}
        </button>
      </div>
    </div>
  );
}
