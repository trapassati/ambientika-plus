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
- **Schedules**: change mode, fan speed and humidity at set times and days, from the panel.
- **Ready-made automations**: a notification when opening the windows helps, off while a window is open, more ventilation after a shower, drying a dark room by day, night mode.
- **Alerts** when a filter needs cleaning, a device goes offline or the cloud stops answering.
- **Damp air protection**: holds the ventilation back while the outdoor air is damper than the indoor air.
- **A dashboard card** for each device, with the same look, to put in the view of each room.
- **Ready for Home Assistant 2027**: no deprecated climate or config flow APIs.
- **One request per device** every 30 seconds, shared by all its entities, instead of one per entity.
- **Logs in again by itself** when the Ambientika token expires, and asks for the new password if it changes.
- **Its own cloud client**, on Home Assistant's shared connection, that tolerates fields missing from older or newer firmware.
- **Temperature and humidity sensors** with long-term statistics, for history graphs and automations.
- **Translated** into Czech, Danish, Dutch, English, French, German, Italian, Polish, Portuguese, Spanish and Swedish.

## Compared with the official integration

The manufacturer, Südwind, maintains an [official integration](https://github.com/ambientika-eu/HomeAssistant-integration-for-Ambientika), and it is a good one. Both projects grew from the same code, and this one reuses some of its ideas and translations, [with credit](#credits).

| | Ambientika Plus | Official |
| --- | --- | --- |
| Climate control and averaged readings | Yes | Yes |
| Twilight sensor sensitivity | Yes | Yes |
| Check that a filter reset worked | Yes | Yes, and it also resets the master of the zone |
| 11 languages | Yes | Yes |
| [Sidebar panel](#the-panel) with history | Yes | No |
| [Dashboard card](#dashboard-card) | Yes | No |
| [Schedules](#schedule) in the interface | Yes | No |
| [Alerts](#alerts) in Repairs | Yes | No |
| [Ready-made automations](#ready-made-automations), set up from the panel | Yes | No |
| Firmware versions | Yes, if the cloud reports them | No |
| Protection from damp outdoor air | [Yes](#damp-air-protection) | Yes, based on the dew point |
| Radon protection | No | Yes |
| Maintained by the manufacturer | No | Yes |

Choose Ambientika Plus if you want a ready-made interface, and the official one if you need radon protection or prefer the manufacturer's own integration. Both use the `ambientika` domain, so only one can be installed at a time.

_Compared on 22 December 2026 with version 1.6.1 of the official integration._

## The panel

### Overview

One card per device with a fan that turns at the current speed level, temperature, humidity, air quality, filter state, humidity alarm and day/night. From the card you can change the mode, fan speed and humidity target, turn the unit on or off, and reset the filter (after a confirmation). With two or more devices, a bar at the top sets the mode or turns every online device on or off at once.

Offline devices are shown as such, with the reason reported by the cloud.

<p align="center">
  <img src="docs/images/overview-dark.png" alt="The overview in dark mode" width="49%">
  <img src="docs/images/mobile.png" alt="The overview on a phone, in Italian" width="24%">
</p>

The panel follows the Home Assistant theme (fonts, sizes and colors, light or dark) and the language of your profile, and works on phones and in the companion app.

### History

Mode, temperature, humidity and water in the air for the last 24 hours, 7 days or 30 days, each in its own plot on the same time axis, with the air quality as a coloured band. The water, in grams per cubic metre, shows whether a mode really dries the room: the percentage also changes with the temperature. With the outdoor sensors of the [damp air protection](#damp-air-protection), a second line shows the outdoor air, at room temperature; while it is lower, ventilation can dry the room. Hover, tap or use the arrow keys for the exact values. The 24 hour range shows a 30 minute average, because single readings jump when the airflow reverses. The 7 and 30 day ranges use Home Assistant long-term statistics, which the recorder keeps indefinitely; mode and air quality go back as far as the recorder keeps states, 10 days by default.

<p align="center">
  <img src="docs/images/history.png" alt="A day of mode, temperature, humidity and water in the air for one device">
</p>

### Schedule

Change the mode at set times: pick the time, the mode (or off), optionally the fan speed and humidity target, the days of the week and the devices. Each schedule can be paused with its switch.

Schedules are ordinary Home Assistant automations (ids starting with `ambientika_`), so they keep working without the panel, survive restarts and backups, and you can also see or extend them under **Settings > Automations & scenes**. Only administrators can create or change them.

<p align="center">
  <img src="docs/images/schedule.png" alt="The schedule tab with the editor open and a list of schedules">
</p>

### Diagnostics

When the last poll happened and whether it worked, plus for each device its serial number, master/slave role and zone, firmware versions (if the cloud reports them), last mode, last status and any cloud error. Each row links to the device page.

<p align="center">
  <img src="docs/images/diagnostics.png" alt="Diagnostics with the account polling state and one row per device">
</p>

## Alerts

The integration raises a repair in **Settings > Repairs** (with a badge on Settings) and shows a banner at the top of the panel when:

- **a filter needs cleaning**: the repair has a button to reset the filter counter once you have cleaned it;
- **a device is offline**: it has not reported to the cloud for more than 30 minutes;
- **the Ambientika cloud is not responding**: no device could be read for more than 15 minutes.

Each alert goes away by itself when the problem is gone.

<p align="center">
  <img src="docs/images/repairs.png" alt="The filter alert in Settings > Repairs, with the button to reset the filter">
</p>

Every alert that starts or ends also fires an `ambientika_alert` event (`type`: `filter`, `offline` or `cloud`; `device`; `active`: true or false). The [drying automation](#ready-made-automations) fires it too when it gives up, with `type: not_drying` and only `active: true`. With it you can get a push notification on your phone:

```yaml
triggers:
  - trigger: event
    event_type: ambientika_alert
    event_data:
      active: true
actions:
  - action: notify.mobile_app_my_phone
    data:
      title: Ambientika
      message: "{{ trigger.event.data.type }} {{ trigger.event.data.device or '' }}"
```

## Damp air protection

On a muggy day ventilation brings water into the house. With this protection a device stops, or slows down, while the outdoor air holds more water than the air in the room, and goes back to its previous mode afterwards.

It is off until you tell it where to read the outdoor air. Under **Settings > Devices & services > Ambientika**, select **Configure** (the gear) and choose:

- an outdoor **temperature** and **humidity** sensor, from any integration, and/or a **weather** service, which is used when the sensors do not answer;
- what to do: **stop** the device, or **slow it down** (heat recovery at low speed; a device in Night mode is left as it is);
- the **minimum difference**, 1 g/m³ by default.

How it works:

- It compares the grams of water per cubic metre at room temperature, not the relative humidity: 97 % at 5 °C is dry air once it is warmed up. In winter it therefore rarely acts.
- The indoor side is the 30 minute average of the device's own sensor. The protection starts at the minimum difference and ends when the outdoor air is no longer damper.
- **If you turn a held back device on, or change its mode**, from Home Assistant or the Ambientika app, it keeps running until the outdoor air is dry again.
- **Automations and schedules** do not get round it: what they set takes effect when the protection ends. Commands that reach Home Assistant without a user, for example from HomeKit, count as automations. Timed extraction always runs.
- While a device is held back, its climate entity has the attribute `held_mode`, the mode it goes back to, and `held_fan_mode` if the fan speed is restored too. Automations that save and restore a mode should use these.
- If there is no outdoor reading for 30 minutes, the devices ventilate again.
- Slave devices follow their master, so only masters are controlled.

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

## Ready-made automations

Open the **Automations** tab of the panel, choose one, fill in the form and save. There is nothing to import and no YAML.

<p align="center">
  <img src="docs/images/automations.png" alt="The automations tab with four automations set up">
</p>

| Automation | What it does | Blueprint |
| --- | --- | --- |
| **When to open the windows** | Notifies you when the room is humid, the CO₂ is high and the outdoor air is drier, then when you can close the windows. Needs temperature and humidity sensors indoors and outdoors; a CO₂ sensor and window contacts are optional. | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftrapassati%2Fambientika-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fambientika%2Fopen_windows.yaml) |
| **Off while a window is open** | Turns the units off when a window or door stays open, and back on in the mode and fan speed they had. Needs a contact sensor. | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftrapassati%2Fambientika-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fambientika%2Fwindow_open.yaml) |
| **More ventilation after a shower** | Runs the units faster while the bathroom is humid, above a fixed value or compared with another room, then puts everything back. Needs a humidity sensor in the bathroom. | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftrapassati%2Fambientika-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fambientika%2Fafter_shower.yaml) |
| **Dry the room during the day** | Between the times you choose, runs the units at a fixed speed while the room is humid, even with the shutters down, then puts everything back. Gives up and notifies if the room does not get drier. | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftrapassati%2Fambientika-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fambientika%2Fdry_room.yaml) |
| **Night mode** | Night mode in the evening, the mode you choose in the morning. By the clock, or following a schedule helper or a switch such as "sleep mode". | [Import](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Ftrapassati%2Fambientika-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fambientika%2Fnight_mode.yaml) |

- They become ordinary Home Assistant automations, so they keep working without the panel and also appear under **Settings > Automations & scenes**. Only administrators can see and change them in the panel.
- The panel installs the [blueprints](https://www.home-assistant.io/docs/automation/using_blueprints/) they are made from by itself, and offers an update when a new version of the integration brings a newer one. Automations made from a blueprint you imported by hand appear in the tab too, and can be changed there.
- If an automation is running when you change it, turn it off or delete it, the panel asks first: the units can stay in the mode it set.
- They work together: a window opened during the extra ventilation, or a night that ends meanwhile, does not leave a unit in the wrong mode.
- Units that were off stay off, and a mode you choose yourself is not changed back.
- A blueprint imported by hand needs version 1.7.0 or newer and is updated separately: in **Settings > Automations & scenes > Blueprints**, choose **Re-import blueprint** from its menu.
- In Smart, Auto and Surveillance the units take a dark room for night and slow down, and Smart does not react to humidity. **Dry the room during the day** uses a mode with a fixed speed instead. A schedule that sets a mode while the room is drying wins until the room is dry.
- **Dry the room during the day** corrects the percentages for the temperature if the device of the humidity sensor measures it too, as the Ambientika does: extraction draws cold air past the sensor, and colder air shows a higher percentage. If the water in the air has not dropped by 5% after 3 hours, it stops until the next day. After drying it waits an hour before it checks the room again.
- **When to open the windows** does not change the units. The room sensors should be away from them: in heat recovery their own sensors also read the air that comes in. The outdoor air counts as dry when it holds at least 20% less water than the room.
- For a mode at fixed times and days, the [schedules](#schedule) in the panel are enough. Do not use them together with the night mode blueprint on the same units.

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

Existing entities are recognized and moved to their new unique IDs, so your devices, entities, dashboards and automations keep working. After the restart you get the panel and the additional sensors listed below.

## Entities

For each device:

| Entity | Type | Notes |
| --- | --- | --- |
| Climate | `climate` | Power, mode (preset), fan speed (low, medium, high; night and turbo are shown when the device chooses them), humidity target (1 dry, 2 normal, 3 moist). Current temperature and humidity. |
| Temperature | `sensor` | °C, with long-term statistics. |
| Humidity | `sensor` | %, with long-term statistics. |
| Temperature (average), Humidity (average) | `sensor` | Mean of the last 30 minutes. Steadier than single readings, which jump because the device keeps reversing its airflow. Unknown for the first minutes after a restart. |
| Air quality | `sensor` | very good, good, medium, poor, bad. |
| Filter status | `sensor` | good, medium, bad. |
| Filter last cleaned | `sensor` | When the filter was last reset, from Home Assistant, the app or the device. The cloud does not report this date, so it is known from the first reset after installing 1.6.0. |
| Filter reset status | `sensor` | Diagnostic. Outcome of the last reset from Home Assistant: idle, running, confirmed, unconfirmed. Idle after a restart. |
| Connection | `binary_sensor` | Diagnostic. On while the cloud has a status for the device; stays readable when the device is offline, with the reason in the `error` attribute. |
| Last update | `sensor` | Diagnostic. When the device last sent its status. |
| Humidity alarm | `binary_sensor` | On when the device reports too much humidity. |
| Twilight sensor | `binary_sensor` | On at night, as detected by the device. |
| Twilight sensor sensitivity | `select` | Off, low, high. Only on devices whose firmware reports it. |
| Damp air protection | `switch` | Leaves this device out of the [damp air protection](#damp-air-protection) when off. Only with an outdoor source configured, not on slaves. |
| Damp air protection active | `binary_sensor` | On while the device is held back. Attributes: `indoor_water` and `outdoor_water` in g/m³, `overridden` when you chose to ventilate anyway. |
| Reset filter | `button` | Tells the device the filter was cleaned or replaced, then checks for about half a minute that it reports a good filter. An automation that presses it gets an error if it does not. |

Modes: Smart, Auto, Heat recovery, Night, Away, Surveillance, Timed extraction, Extraction, Intake, Master → slave flow, Slave → master flow, Off. Turning a device on restores the mode it had before it was switched off.

## Good to know

- Everything goes through the **Ambientika cloud**: without internet, or when the cloud is down, the devices show as unavailable. There is no local API.
- If the Ambientika **password changes**, Home Assistant asks for the new one under Settings > Devices & services, without removing the integration. Expired sessions are renewed on their own.
- Data is read every **30 seconds**. A device becomes unavailable after three failed readings in a row. The refresh button in the panel asks for new data right away.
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

Based on the [original integration](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika) and, up to 1.5.0, on the [ambientika_py](https://pypi.org/project/ambientika-py/) library. It includes the fixes proposed upstream in [#136](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/136), [#137](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/137), [#140](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/140), [#141](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/141) and [#142](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/142). Version 1.7.0 takes over ideas and the entity migration approach of the [manufacturer's integration](https://github.com/ambientika-eu/HomeAssistant-integration-for-Ambientika) (MIT, Südwind GmbH), and 1.9.0 the texts both have in common in eight of its languages. Icons from [Material Design Icons](https://pictogrammers.com/library/mdi/).

Not affiliated with or endorsed by Südwind or Ambientika. Released under the [MIT license](LICENSE).
