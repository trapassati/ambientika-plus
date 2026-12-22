import { isSlave } from "./hooks";
import { format } from "./i18n";
import { relativeTime, type PanelContext } from "./App";
import { Icon, mdiOpenInNew } from "./icons";
import type { AmbientikaDevice, DevicesResponse } from "./types";

export function Diagnostics({ ctx, data }: { ctx: PanelContext; data: DevicesResponse }) {
  const { hass, t } = ctx;

  const errorText = (error: string | null) => {
    if (!error) return t.none;
    if (error === "missing_status") return t.error_missing_status;
    return error.replace(/^http:/, "HTTP ").replace(/^exception:/, "");
  };

  return (
    <div className="ak-diagnostics">
      <section className="ak-card">
        <h2 className="ak-card-title">{t.accounts}</h2>
        <div className="ak-table-wrap">
          <table className="ak-table">
            <thead>
              <tr>
                <th />
                <th>{t.last_poll}</th>
                <th>{t.poll_interval}</th>
              </tr>
            </thead>
            <tbody>
              {data.accounts.map((account) => (
                <tr key={account.entry_id}>
                  <td>
                    <span className={`ak-dot-status ${account.last_update_success ? "is-ok" : "is-error"}`} />
                    {account.title}
                  </td>
                  <td>
                    {account.last_update ? relativeTime(account.last_update, hass) : t.never} ·{" "}
                    {account.last_update_success ? t.poll_ok : t.poll_failed}
                  </td>
                  <td>
                    {account.update_interval
                      ? account.update_interval < 60
                        ? format(t.seconds, { n: account.update_interval })
                        : format(t.minutes, { n: Math.round(account.update_interval / 60) })
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="ak-card">
        <h2 className="ak-card-title">{t.devices}</h2>
        <div className="ak-table-wrap">
          <table className="ak-table">
            <thead>
              <tr>
                <th />
                <th>{t.serial}</th>
                <th>{t.role}</th>
                <th>{t.firmware}</th>
                <th>{t.last_mode}</th>
                <th>{t.last_seen}</th>
                <th>{t.filter_reset}</th>
                <th>{t.error}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {data.devices.map((device) => (
                <tr key={device.serial_number}>
                  <td>
                    <span className={`ak-dot-status ${device.available ? "is-ok" : "is-error"}`} />
                    {device.name}
                    {device.room && device.room !== device.name && (
                      <div className="ak-muted ak-small">{device.room}</div>
                    )}
                  </td>
                  <td className="ak-mono">{device.serial_number}</td>
                  <td>
                    {isSlave(device) ? t.slave : t.master} ·{" "}
                    {format(t.zone, { zone: device.zone_index + 1 })}
                  </td>
                  <td>
                    <Firmware device={device} />
                  </td>
                  <td>
                    {device.status?.last_operating_mode
                      ? t.modes[device.status.last_operating_mode] ?? device.status.last_operating_mode
                      : "—"}
                  </td>
                  <td>{device.last_seen ? relativeTime(device.last_seen, hass) : t.never}</td>
                  <td>{device.filter_reset ? relativeTime(device.filter_reset, hass) : "—"}</td>
                  <td className={device.error ? "ak-warning-text" : ""}>{errorText(device.error)}</td>
                  <td>
                    {device.device_id && (
                      <a
                        className="ak-icon-button is-small"
                        href={`/config/devices/device/${device.device_id}`}
                        title={t.open_device}
                        aria-label={t.open_device}
                        onClick={(event) => {
                          // Navigate inside the Home Assistant single page app.
                          event.preventDefault();
                          history.pushState(null, "", `/config/devices/device/${device.device_id}`);
                          window.dispatchEvent(new CustomEvent("location-changed"));
                        }}
                      >
                        <Icon path={mdiOpenInNew} size={18} />
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <p className="ak-muted ak-small ak-note">{t.cloud_note}</p>
    </div>
  );
}

/** The controller version first, then the ones of the radio module. */
function Firmware({ device }: { device: AmbientikaDevice }) {
  const { controller, radio, radio_at } = device.firmware ?? {};
  if (!controller && !radio && !radio_at) return <>—</>;
  return (
    <>
      {controller}
      {radio && <div className="ak-muted ak-small">Radio {radio}</div>}
      {radio_at && <div className="ak-muted ak-small">Radio AT {radio_at}</div>}
    </>
  );
}
