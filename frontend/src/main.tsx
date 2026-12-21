import { createRoot, type Root } from "react-dom/client";
import { App } from "./App";
import styles from "./styles.css?inline";
import type { Hass } from "./types";
import "./card";

/**
 * Home Assistant mounts custom panels as a web component and sets `hass`,
 * `narrow`, `route` and `panel` on it. React renders into the shadow root so
 * the panel styles never leak into the rest of the frontend.
 */
class AmbientikaPanel extends HTMLElement {
  private root?: Root;
  private _hass?: Hass;
  private _narrow = false;

  set hass(hass: Hass) {
    this._hass = hass;
    this.render();
  }

  set narrow(narrow: boolean) {
    this._narrow = narrow;
    this.render();
  }

  connectedCallback(): void {
    const shadow = this.shadowRoot ?? this.attachShadow({ mode: "open" });
    if (!this.root) {
      const style = document.createElement("style");
      style.textContent = styles;
      const mount = document.createElement("div");
      mount.className = "ak-root";
      shadow.replaceChildren(style, mount);
      this.root = createRoot(mount);
    }
    this.render();
  }

  disconnectedCallback(): void {
    this.root?.unmount();
    this.root = undefined;
  }

  private render(): void {
    if (!this.root || !this._hass) return;
    this.root.render(
      <App hass={this._hass} narrow={this._narrow} host={this} />,
    );
  }
}

if (!customElements.get("ambientika-panel")) {
  customElements.define("ambientika-panel", AmbientikaPanel);
}
