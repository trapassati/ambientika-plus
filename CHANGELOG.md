# Changelog

Each `## X.Y.Z` section becomes the notes of a GitHub release: when the version
at the top changes on `main`, the release workflow publishes it. Keep it equal
to `version` in `custom_components/ambientika/manifest.json`.

## 1.5.0

- **Schedules** in the panel: change mode, fan speed and humidity target at set times and days, for one or more devices. They are saved as normal Home Assistant automations, so they also show up under Settings > Automations. See the [README](https://github.com/trapassati/ambientika-plus#schedule).
- **Alerts** in Settings > Repairs and in the panel when a filter needs cleaning (with a button to reset it), a device has been offline for 30 minutes or the cloud has not answered for 15 minutes. Each alert also fires an `ambientika_alert` event for push notifications. See the [README](https://github.com/trapassati/ambientika-plus#alerts).

## 1.4.0

- **Dashboard card** `custom:ambientika-card`: the device card of the panel for any dashboard, with a visual editor (device, name, controls on or off). It loads automatically, no resource to add. See the [README](https://github.com/trapassati/ambientika-plus#dashboard-card).

## 1.3.1

- The Marketplace now shows this fork's maintainer instead of the original authors.

## 1.3.0

First release of **Ambientika Plus**, an unofficial fork of [ambientika/HomeAssistant-integration-for-Ambientika](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika). The domain stays `ambientika`: it replaces the original integration in place and keeps your entities and automations. Back up Home Assistant before switching.

### New
- **Ambientika panel** in the sidebar: overview with controls and actions for all devices, filter reset with confirmation, 24 h / 7 day / 30 day history, diagnostics. Light and dark theme, English, Italian and German, works on phones.
- Temperature and humidity sensors with long-term statistics.
- Italian translation, named filter reset button, twilight sensor ([upstream #142](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/142)) and local brand icons ([upstream #137](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/137)).

### Fixed
- Ready for Home Assistant 2027: no more `CONN_CLASS_CLOUD_POLL` ([upstream #140](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/140)) or non-native climate temperature properties ([upstream #141](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/141)).
- One shared status request per device instead of one per entity, quieter logs for offline devices ([upstream #136](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/136)).
- Logs in again by itself when the Ambientika token expires.
- Changing the fan speed or humidity no longer turns Smart mode into Auto or resets the Dry level.
- Turning a device on restores its last mode instead of always Auto.
- Rejected changes now show an error in Home Assistant.
- New installs get `climate.<room>` instead of `climate.<room>_<room>`.
