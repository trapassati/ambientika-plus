import { createRoot, type Root } from "react-dom/client";
import { useCallback, useMemo } from "react";
import { DeviceCard } from "./Overview";
import { useDevices, errorMessage } from "./hooks";
import { getStrings, format } from "./i18n";
import styles from "./styles.css?inline";
import type { PanelContext } from "./App";
import type { AmbientikaDevice, Hass } from "./types";

/**
 * Dashboard card: `type: custom:ambientika-card`.
 *
 *   entity: climate.soggiorno   # the climate entity of the device
 *   name: Living room           # optional, replaces the device name
 *   show_controls: true         # optional, mode/fan/humidity/filter reset
 */
export interface CardConfig {
  type: string;
  entity?: string;
  name?: string;
  show_controls?: boolean;
}

function findDevice(devices: AmbientikaDevice[], config: CardConfig) {
  return devices.find((device) => device.entities.climate === config.entity);
}

function toast(host: HTMLElement, message: string) {
  // Home Assistant shows this as its own snackbar.
  host.dispatchEvent(
    new CustomEvent("hass-notification", { detail: { message }, bubbles: true, composed: true }),
  );
}

function CardApp({ hass, config, host }: { hass: Hass; config: CardConfig; host: HTMLElement }) {
  const t = useMemo(() => getStrings(hass.locale?.language ?? hass.language), [
    hass.locale?.language,
    hass.language,
  ]);
  const { data, error, reload } = useDevices(hass);

  const notify = useCallback((text: string) => toast(host, text), [host]);
  const run = useCallback(
    async (action: () => Promise<unknown>, done?: string) => {
      try {
        await action();
        if (done) notify(done);
        reload();
      } catch (err) {
        notify(format(t.action_failed, { error: errorMessage(err) }));
      }
    },
    [notify, reload, t],
  );
  const ctx: PanelContext = { hass, t, notify, run };

  if (!config.entity) return <div className="ak-card ak-empty">{t.card_pick_device}</div>;
  if (error && !data) return <div className="ak-card ak-banner is-error">{format(t.load_error, { error })}</div>;
  if (!data) return <div className="ak-card ak-empty">{t.loading}</div>;

  const device = findDevice(data.devices, config);
  if (!device) {
    return <div className="ak-card ak-banner is-error">{format(t.card_not_found, { entity: config.entity })}</div>;
  }
  const shown = config.name ? { ...device, name: config.name, room: null } : device;
  return <DeviceCard ctx={ctx} device={shown} showControls={config.show_controls !== false} />;
}

class AmbientikaCard extends HTMLElement {
  private root?: Root;
  private _hass?: Hass;
  private _config?: CardConfig;

  static getConfigElement() {
    return document.createElement("ambientika-card-editor");
  }

  static getStubConfig(hass: Hass) {
    const climate = Object.keys(hass.states).find(
      (id) => id.startsWith("climate.") && hass.states[id].attributes.preset_modes?.includes("ManualHeatRecovery"),
    );
    return { entity: climate ?? "", show_controls: true };
  }

  setConfig(config: CardConfig) {
    if (!config) throw new Error("Invalid configuration");
    this._config = config;
    this.render();
  }

  set hass(hass: Hass) {
    this._hass = hass;
    this.render();
  }

  getCardSize() {
    return this._config?.show_controls === false ? 4 : 8;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  connectedCallback() {
    const shadow = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    if (!this.root) {
      const style = document.createElement("style");
      style.textContent = `${styles}\n.ak-app{background:none;min-height:0}.ak-card{height:100%}`;
      const mount = document.createElement("div");
      mount.className = "ak-app is-card";
      shadow.replaceChildren(style, mount);
      this.root = createRoot(mount);
    }
    this.render();
  }

  disconnectedCallback() {
    this.root?.unmount();
    this.root = undefined;
  }

  private render() {
    if (!this.root || !this._hass || !this._config) return;
    this.root.render(<CardApp hass={this._hass} config={this._config} host={this} />);
  }
}

/** Visual editor: pick the device and whether to show the controls. */
class AmbientikaCardEditor extends HTMLElement {
  private root?: Root;
  private _hass?: Hass;
  private _config: CardConfig = { type: "custom:ambientika-card" };

  setConfig(config: CardConfig) {
    this._config = config;
    this.render();
  }

  set hass(hass: Hass) {
    this._hass = hass;
    this.render();
  }

  connectedCallback() {
    const shadow = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    if (!this.root) {
      const style = document.createElement("style");
      style.textContent = `${styles}\n.ak-app{background:none;min-height:0}`;
      const mount = document.createElement("div");
      mount.className = "ak-app";
      shadow.replaceChildren(style, mount);
      this.root = createRoot(mount);
    }
    this.render();
  }

  disconnectedCallback() {
    this.root?.unmount();
    this.root = undefined;
  }

  private change(patch: Partial<CardConfig>) {
    const config = { ...this._config, ...patch };
    if (!config.name) delete config.name;
    this._config = config;
    this.dispatchEvent(new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }));
    this.render();
  }

  private render() {
    if (!this.root || !this._hass) return;
    this.root.render(
      <Editor hass={this._hass} config={this._config} onChange={(patch) => this.change(patch)} />,
    );
  }
}

function Editor({
  hass,
  config,
  onChange,
}: {
  hass: Hass;
  config: CardConfig;
  onChange: (patch: Partial<CardConfig>) => void;
}) {
  const t = getStrings(hass.locale?.language ?? hass.language);
  const { data } = useDevices(hass);
  return (
    <div className="ak-editor">
      <label className="ak-field">
        <span className="ak-label">{t.card_device}</span>
        <select
          className="ak-select"
          value={config.entity ?? ""}
          onChange={(event) => onChange({ entity: event.target.value })}
        >
          <option value="">{t.card_pick_device}</option>
          {(data?.devices ?? []).map((device) =>
            device.entities.climate ? (
              <option key={device.serial_number} value={device.entities.climate}>
                {device.name}
                {device.room && device.room !== device.name ? ` (${device.room})` : ""}
              </option>
            ) : null,
          )}
        </select>
      </label>
      <label className="ak-field">
        <span className="ak-label">{t.card_name}</span>
        <input
          className="ak-select"
          value={config.name ?? ""}
          placeholder={t.card_name_hint}
          onChange={(event) => onChange({ name: event.target.value })}
        />
      </label>
      <label className="ak-check">
        <input
          type="checkbox"
          checked={config.show_controls !== false}
          onChange={(event) => onChange({ show_controls: event.target.checked })}
        />
        {t.card_show_controls}
      </label>
    </div>
  );
}

if (!customElements.get("ambientika-card")) {
  customElements.define("ambientika-card", AmbientikaCard);
  customElements.define("ambientika-card-editor", AmbientikaCardEditor);
  const w = window as unknown as { customCards?: unknown[] };
  w.customCards = w.customCards ?? [];
  w.customCards.push({
    type: "ambientika-card",
    name: "Ambientika",
    description: "Temperature, humidity, air quality, filter and controls of one Ambientika unit.",
    preview: true,
    documentationURL: "https://github.com/trapassati/ambientika-plus#dashboard-card",
  });
}
