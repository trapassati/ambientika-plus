<p align="center">
  <img src="custom_components/ambientika/brand/icon.png" alt="" width="96" height="96">
</p>

<h1 align="center">Ambientika Plus</h1>

<p align="center">
  Control and monitor <a href="https://www.ambientika.eu">Ambientika</a> ventilation units from Home Assistant, with a dedicated sidebar panel.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Marketplace%20%2F%20HACS-custom%20repository-41BDF5?style=flat-square" alt="Marketplace or HACS custom repository">
  <a href="https://github.com/trapassati/ambientika-plus/releases"><img src="https://img.shields.io/github/v/release/trapassati/ambientika-plus?style=flat-square" alt="Latest release"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.1%2B-18BCF2?style=flat-square" alt="Home Assistant 2025.1 or newer">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/trapassati/ambientika-plus?style=flat-square" alt="MIT license"></a>
</p>

<p align="center">
  <img src="docs/images/overview.png" alt="The Ambientika panel: one card per device with temperature, humidity, air quality, filter state and controls">
</p>

> [!NOTE]
> This is an **unofficial fork** of [ambientika/HomeAssistant-integration-for-Ambientika](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika). It keeps the `ambientika` domain, so it replaces the original integration in place and your entities and automations stay as they are.

## Highlights

- **A panel in the sidebar** for every user: all devices at a glance, controls, history and diagnostics.
- **A dashboard card** for each device, with the same look, to put in the view of each room.
- **Ready for Home Assistant 2027**: no deprecated climate or config flow APIs.
- **One request per device** every 5 minutes, shared by all its entities, instead of one per entity.
- **Logs in again by itself** when the Ambientika token expires.
- **Temperature and humidity sensors** with long-term statistics, for history graphs and automations.
- **Translated** into English, Italian and German.

## The panel

### Overview

One card per device with temperature, humidity, air quality, filter state, humidity alarm and day/night. From the card you can change the mode, fan speed and humidity target, turn the unit on or off, and reset the filter (after a confirmation). With two or more devices, a bar at the top sets the mode or turns every online device on or off at once.

Offline devices are shown as such, with the reason reported by the cloud.

<p align="center">
  <img src="docs/images/overview-dark.png" alt="The overview in dark mode" width="49%">
  <img src="docs/images/mobile.png" alt="The overview on a phone, in Italian" width="24%">
</p>

The panel follows the Home Assistant theme (light or dark) and the language of your profile, and works on phones and in the companion app.

### History

Temperature and humidity for the last 24 hours, 7 days or 30 days, with the air quality as a coloured band. Hover or tap for the exact values. The 7 and 30 day ranges use Home Assistant long-term statistics, which the recorder keeps indefinitely.

<p align="center">
  <img src="docs/images/history.png" alt="Seven days of temperature and humidity for one device">
</p>

### Diagnostics

When the last poll happened and whether it worked, plus for each device its serial number, master/slave role and zone, last mode, last status and any cloud error. Each row links to the device page.

<p align="center">
  <img src="docs/images/diagnostics.png" alt="Diagnostics with the account polling state and one row per device">
</p>

## Dashboard card

Each device can also go on any dashboard, for example in the view of its room. The card is loaded automatically: in edit mode choose **Add card > Ambientika** and pick the device.

<p align="center">
  <img src="docs/images/card.png" alt="Ambientika cards in a sections dashboard, with and without controls">
</p>

```yaml
type: custom:ambientika-card
entity: climate.living_room   # the climate entity of the device
name: Living room             # optional
show_controls: true           # optional: mode, fan speed, humidity target and filter reset
```

With `show_controls: false` the card shows only the readings and the power button, which fits half a section.

## Installation

### Marketplace (Home Assistant 2026.11 and newer)

Since 2026.11 HACS is built into Home Assistant as the **Marketplace**.

1. Go to **Settings > Marketplace** and select **Add from link** in the upper-right corner.
2. Enter `trapassati/ambientika-plus` and select **Add** (connect GitHub if asked; choose **Integration** if asked for the type).
3. Open **Ambientika Plus**, install it and restart Home Assistant.

### HACS (older versions)

1. Open HACS, then the three dots menu > **Custom repositories**.
2. Add `https://github.com/trapassati/ambientika-plus` with type **Integration**.
3. Search for **Ambientika Plus**, download it and restart Home Assistant.

### Manual

Copy `custom_components/ambientika` from the [latest release](https://github.com/trapassati/ambientika-plus/releases) into `config/custom_components/ambientika` and restart Home Assistant.

### Set up

Go to **Settings > Devices & services > Add integration**, search for **Ambientika** and sign in with the email and password of the Ambientika app.

[![Open your Home Assistant instance and start setting up the integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ambientika)

## Switching from the original integration

1. Make a backup of Home Assistant.
2. In the Marketplace (or HACS), remove the original **Ambientika** repository, keeping the integration configured, then add this one as described above.
3. Restart Home Assistant.

Because the domain and the unique IDs are the same, your devices, entities, dashboards and automations keep working. After the restart you get the panel and two new sensors per device (temperature and humidity).

## Entities

For each device:

| Entity | Type | Notes |
| --- | --- | --- |
| Climate | `climate` | Power, mode (preset), fan speed (low, medium, high), humidity target (1 dry, 2 normal, 3 moist). Current temperature and humidity. |
| Temperature | `sensor` | °C, with long-term statistics. |
| Humidity | `sensor` | %, with long-term statistics. |
| Air quality | `sensor` | very good, good, medium, poor, bad. |
| Filter status | `sensor` | good, medium, bad. |
| Humidity alarm | `binary_sensor` | On when the device reports too much humidity. |
| Twilight sensor | `binary_sensor` | On at night, as detected by the device. |
| Reset filter | `button` | Tells the device the filter was cleaned or replaced. |

Modes: Smart, Auto, Heat recovery, Night, Away, Surveillance, Timed extraction, Extraction, Intake, Master → slave flow, Slave → master flow, Off. Turning a device on restores the mode it had before it was switched off.

## Good to know

- Everything goes through the **Ambientika cloud**: without internet, or when the cloud is down, the devices show as unavailable. There is no local API.
- Data is read every **5 minutes**. The refresh button in the panel asks for new data right away.
- A **slave** device follows the master of its zone, so some changes may be overridden by the master.

## Development

The integration is in `custom_components/ambientika`. Tests and lint:

```sh
python -m pip install -r requirements.txt
scripts/lint
python -m unittest discover -s tests
```

The panel source is in `frontend/` (React, Vite, GSAP). The built file `custom_components/ambientika/frontend/ambientika-panel.js` is committed, because HACS installs only `custom_components/ambientika`. CI fails if it is out of date.

```sh
cd frontend
npm ci
npm run build   # or: npm run dev, to rebuild on every change
```

To publish a release, add a `## X.Y.Z` section at the top of [CHANGELOG.md](CHANGELOG.md) and set the same `version` in `manifest.json`. When that reaches `main`, the release workflow creates the tag, the release notes and `ambientika.zip`.

Contributions are welcome: see the [contribution guidelines](CONTRIBUTING.md).

## Credits

Based on the [original integration](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika) and on the [ambientika_py](https://pypi.org/project/ambientika/) library. It includes the fixes proposed upstream in [#136](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/136), [#137](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/137), [#140](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/140), [#141](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/141) and [#142](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/142). Icons from [Material Design Icons](https://pictogrammers.com/library/mdi/).

Not affiliated with or endorsed by Südwind or Ambientika. Released under the [MIT license](LICENSE).
