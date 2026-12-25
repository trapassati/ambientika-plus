import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { gsap } from "gsap";
import { getStrings, format, type Strings } from "./i18n";
import { useDevices, errorMessage, prefersReducedMotion } from "./hooks";
import { Overview } from "./Overview";
import { History } from "./History";
import { Diagnostics } from "./Diagnostics";
import { AutomationsPanel } from "./Automations";
import { SchedulePanel } from "./Schedule";
import { Icon, mdiMenu, mdiRefresh } from "./icons";
import type { Hass } from "./types";

type Tab = "overview" | "history" | "schedule" | "automations" | "diagnostics";

export interface Toast {
  id: number;
  text: string;
  kind: "info" | "error";
}

export interface PanelContext {
  hass: Hass;
  t: Strings;
  notify: (text: string, kind?: Toast["kind"]) => void;
  run: (action: () => Promise<unknown>, done?: string) => Promise<void>;
}

export function App({ hass, narrow, host }: { hass: Hass; narrow: boolean; host: HTMLElement }) {
  const t = useMemo(() => getStrings(hass.locale?.language ?? hass.language), [
    hass.locale?.language,
    hass.language,
  ]);
  const { data, error, refreshing, refresh, reload } = useDevices(hass);
  const [tab, setTab] = useState<Tab>("overview");
  const [toasts, setToasts] = useState<Toast[]>([]);
  const contentRef = useRef<HTMLDivElement>(null);

  const notify = useCallback((text: string, kind: Toast["kind"] = "info") => {
    const id = Date.now() + Math.random();
    setToasts((current) => [...current, { id, text, kind }]);
    window.setTimeout(() => setToasts((current) => current.filter((x) => x.id !== id)), 4000);
  }, []);

  const run = useCallback(
    async (action: () => Promise<unknown>, done?: string) => {
      try {
        await action();
        if (done) notify(done);
        reload();
      } catch (err) {
        notify(format(t.action_failed, { error: errorMessage(err) }), "error");
      }
    },
    [notify, reload, t],
  );

  const ctx: PanelContext = { hass, t, notify, run };

  // Fade the content in when switching tabs.
  useEffect(() => {
    if (!contentRef.current || prefersReducedMotion()) return;
    gsap.fromTo(
      contentRef.current,
      { autoAlpha: 0, y: 8 },
      { autoAlpha: 1, y: 0, duration: 0.3, ease: "power2.out" },
    );
  }, [tab]);

  const alerts = data?.accounts.flatMap((account) => account.alerts ?? []) ?? [];

  const openRepairs = () => {
    history.pushState(null, "", "/config/repairs");
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  };

  const toggleMenu = () =>
    host.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true }));

  const lastUpdate = data?.accounts
    .map((account) => account.last_update)
    .filter((value): value is string => !!value)
    .sort()
    .at(-1);

  return (
    <div className={`ak-app${narrow ? " is-narrow" : ""}`}>
      <header className="ak-toolbar">
        {narrow && (
          <button className="ak-icon-button" onClick={toggleMenu} aria-label="Menu">
            <Icon path={mdiMenu} />
          </button>
        )}
        <h1 className="ak-title">{t.title}</h1>
        <nav className="ak-tabs" role="tablist">
          {(["overview", "history", "schedule", "automations", "diagnostics"] as Tab[]).map((name) => (
            <button
              key={name}
              role="tab"
              aria-selected={tab === name}
              className={`ak-tab${tab === name ? " is-active" : ""}`}
              onClick={() => setTab(name)}
            >
              {t[`tab_${name}`]}
            </button>
          ))}
        </nav>
        <div className="ak-toolbar-end">
          {!narrow && (
            <span className="ak-muted ak-small">
              {format(t.updated, { time: lastUpdate ? relativeTime(lastUpdate, hass) : t.never })}
            </span>
          )}
          <button
            className={`ak-icon-button${refreshing ? " is-spinning" : ""}`}
            onClick={refresh}
            disabled={refreshing}
            aria-label={refreshing ? t.refreshing : t.refresh}
            title={refreshing ? t.refreshing : t.refresh}
          >
            <Icon path={mdiRefresh} />
          </button>
        </div>
      </header>

      <main className="ak-content" ref={contentRef}>
        {alerts.length > 0 && (
          <div className="ak-banner is-warn ak-alerts" role="status">
            <ul>
              {alerts.map((alert) => (
                <li key={`${alert.type}-${alert.serial_number ?? ""}`}>
                  {format(t[`alert_${alert.type}`], { device: alert.device ?? "" })}
                </li>
              ))}
            </ul>
            {hass.user?.is_admin && (
              <button className="ak-button is-small" onClick={openRepairs}>
                {t.alert_open_repairs}
              </button>
            )}
          </div>
        )}
        {error && !data && <div className="ak-banner is-error">{format(t.load_error, { error })}</div>}
        {!data && !error && <div className="ak-empty">{t.loading}</div>}
        {data && data.devices.length === 0 && <div className="ak-empty">{t.no_devices}</div>}
        {data && data.devices.length > 0 && (
          <>
            {tab === "overview" && <Overview ctx={ctx} devices={data.devices} />}
            {tab === "history" && <History ctx={ctx} devices={data.devices} accounts={data.accounts} />}
            {tab === "schedule" && <SchedulePanel ctx={ctx} devices={data.devices} />}
            {tab === "automations" && (
              <AutomationsPanel
                ctx={ctx}
                devices={data.devices}
                outdoor={data.accounts.find((account) => account.outdoor?.temperature)?.outdoor}
              />
            )}
            {tab === "diagnostics" && <Diagnostics ctx={ctx} data={data} />}
          </>
        )}
      </main>

      <div className="ak-toasts" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`ak-toast is-${toast.kind}`}>
            {toast.text}
          </div>
        ))}
      </div>
    </div>
  );
}

export function relativeTime(iso: string, hass: Hass): string {
  const seconds = Math.round((new Date(iso).getTime() - Date.now()) / 1000);
  const formatter = new Intl.RelativeTimeFormat(hass.locale?.language ?? hass.language, {
    numeric: "auto",
  });
  const abs = Math.abs(seconds);
  if (abs < 60) return formatter.format(seconds, "second");
  if (abs < 3600) return formatter.format(Math.round(seconds / 60), "minute");
  if (abs < 86400) return formatter.format(Math.round(seconds / 3600), "hour");
  return formatter.format(Math.round(seconds / 86400), "day");
}
