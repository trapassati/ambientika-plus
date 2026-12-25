# Changelog

Each `## X.Y.Z` section becomes the notes of a GitHub release: when the version
at the top changes on `main`, the release workflow publishes it. Keep it equal
to `version` in `custom_components/ambientika/manifest.json`.

## 1.13.0

### New
- **When to open the windows**, a new ready-made automation: it notifies you when the room is humid, the CO₂ is high and the outdoor air holds clearly less water, and then when the windows have been open long enough. Notifications appear in Home Assistant and on the phones you choose, at most every 4 hours, and only while someone is home if you like. The CO₂ sensor is optional; the second notification needs a contact sensor on the windows. Find it in the **Automations** tab of the panel.

## 1.12.0

### New
- **The history shows more**: which mode the device was in, and the grams of water per cubic metre of air, a measure that does not change with the temperature. If you chose outdoor sensors for the damp air protection, the outdoor air is there too. While it holds less water than the room, ventilation can dry it.
- **Dry the room during the day gives up when it does not help**: if the air holds nearly as much water after 3 hours, the units go back to their previous mode until the next day. You get a notification in Home Assistant, and an `ambientika_alert` event of type `not_drying` for your phone. The hours and the text can be changed under **More options**.

### Changed
- **Dry the room during the day** no longer mistakes cold air for damp air. Extraction cools the sensor of the unit, and colder air shows a higher percentage with the same water in it, so the stop value could stay out of reach all day. The percentages now refer to the temperature the room had at the start, if the humidity sensor's device measures the temperature too.
- After drying, or after a restart in the middle of it, the automation waits an hour before it starts again, so that the sensor can warm up.

For the automations you already have, select **Update** in the **Automations** tab of the panel. To get the notification in your language, open the automation there and save it.

## 1.11.0

### New
- **Automations tab in the panel**: set up the ready-made automations with a form, without importing blueprints. You can edit them, pause them and delete them there, and automations made from blueprints you imported earlier appear too.
- **Dry the room during the day**, a new ready-made automation: while the room is humid it runs the units at a fixed speed, so they do not slow down when the shutters are closed, and then puts back the mode they had.

## 1.10.1

### Changed
- The fans on the cards turn at a third of their previous speed, which is easier on the eyes. The differences between the levels stay the same.

## 1.10.0

### New
- **The filter reset is checked**: the cloud accepts a reset without saying whether the device carried it out, so the integration now reads the status again for about half a minute. The alert goes away and the cleaning date is recorded only once the device reports a good filter. Otherwise the panel, the card and the repair say that the reset was not confirmed. A new diagnostic sensor, **Filter reset status**, shows the outcome.
- **Firmware versions** of the controller and the radio module in the Diagnostics tab, and on the device page of Home Assistant, for devices whose versions the cloud reports. They are read again every six hours.

### Changed
- Pressing **Reset filter** from an automation now waits for the check, and fails if the device does not confirm the reset.

## 1.9.0

### New
- **Damp air protection**: a device stops, or slows down, while the outdoor air holds more water than the indoor air, and then goes back to its previous mode. Off until you choose an outdoor temperature and humidity sensor, or a weather service, under **Settings > Devices & services > Ambientika > Configure**. The panel and the card show when it is active, and each device has a switch to leave it out. A device you turn on yourself keeps running. See the [README](https://github.com/trapassati/ambientika-plus#damp-air-protection).
- **Eight more languages** for the integration, the panel and the card: Czech, Danish, Dutch, French, Polish, Portuguese, Spanish and Swedish. Entity and mode names come from the [manufacturer's integration](https://github.com/ambientika-eu/HomeAssistant-integration-for-Ambientika) (MIT, Südwind GmbH); the rest is new and has not been checked by native speakers, so corrections are welcome.

## 1.8.0

### New
- **A fan on every card** that turns at the current speed level (Night, Low, Medium, High or Turbo), speeds up and slows down smoothly, and stops when the device is off. The ring around it shows the level. The cloud reports only the level, so the rotation is illustrative. It stands still if your system asks for reduced motion.
- **Redesigned history chart**: temperature, humidity and air quality are now separate plots on one time axis, each with its lowest, average and highest value. Pointing at the chart, or using the arrow keys, shows all three at that moment.

### Changed
- The 24 hour chart shows a 30 minute average, because single readings jump when the airflow reverses. The 7 and 30 day charts also shade the range from the lowest to the highest reading.
- Fonts, text sizes, corners, buttons, menus and colors of the panel and the card follow the current Home Assistant theme.
- Numbers use the decimal separator of your language.

### Fixed
- Times when a device was unavailable are a gap in the chart instead of a straight line.

## 1.7.0

Several of these come from a comparison with the [manufacturer's integration](https://github.com/ambientika-eu/HomeAssistant-integration-for-Ambientika).

### New
- **Temperature (average)** and **Humidity (average)** sensors over the last 30 minutes. The device reverses its airflow all the time, so single readings jump; the averages suit dashboards and automations better.
- **Twilight sensor sensitivity** select (off, low, high), for devices whose firmware has the setting.

### Changed
- Data is read every 30 seconds instead of every 5 minutes, several devices at a time.
- A device keeps its last values until three readings in a row have failed. Before, a single failed reading made it unavailable.
- A change you make stays visible until the device reports it, for up to 90 seconds.
- Entities are tied to the serial number of the device, so renaming it in the Ambientika app no longer creates them a second time. Existing entities are moved at the first start: entity IDs, names and history stay the same. **Make a backup first: going back to 1.6 or older creates the entities a second time.**

### Fixed
- The fan speeds Night and Turbo, which the device chooses itself, are now shown. Before, changing the mode or humidity target while one was active set the fan to low.
- Slave devices could be shown as masters in the panel.

## 1.6.0

### New
- **Filter last cleaned** sensor: when the filter was last reset, whether from Home Assistant, the app or the device. The cloud does not give this date, so it starts with the first reset after the update. Also shown in the panel's Diagnostics tab.
- **Connection** sensor (diagnostic): stays readable when a device is offline, with the reason from the cloud.
- **Last update** sensor (diagnostic): when the device last sent its status.
- **New password flow**: if Ambientika refuses the password, Home Assistant asks for the new one instead of failing.

### Changed
- The integration now talks to the cloud with its own client instead of `ambientika_py`: it uses Home Assistant's shared connection, renews the token by itself (once, even with many devices), and no longer breaks when the cloud leaves out a field. The twilight sensor setting of newer firmware is kept when changing mode.
- When the cloud is down at startup, Home Assistant retries the setup later instead of showing an error.
- Tests: from 19 to 39.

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
