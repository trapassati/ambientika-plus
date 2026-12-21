# Ambientika Plus

> **Unofficial fork** of [ambientika/HomeAssistant-integration-for-Ambientika](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika).
> It keeps the `ambientika` domain, so it replaces the original integration in place: existing entities and automations are kept.
> Back up Home Assistant before switching.
>
> Changes compared to the original:
> - Compatible with the Home Assistant 2027 climate and config flow changes ([#140](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/140), [#141](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/141)).
> - One shared status update for all entities of a device, with quieter logs for offline devices ([#136](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/136)).
> - Logs in again automatically when the Ambientika token expires.
> - Italian translation, named filter reset button and twilight sensor ([#142](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/142)).
> - Local brand icons ([#137](https://github.com/ambientika/HomeAssistant-integration-for-Ambientika/pull/137)).
> - The climate entity no longer repeats the device name on new installs.

<!-- **This integration will set up the following platforms.**

| Platform        | Description                         |
| --------------- | ----------------------------------- |
| `binary_sensor` | Show something `True` or `False`.   |
| `sensor`        | Show info from blueprint API.       |
| `switch`        | Switch something `True` or `False`. | -->

## How to Install

[![Open your Home Assistant instance and open the repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg?style=flat-square)](https://my.home-assistant.io/redirect/hacs_repository/?owner=trapassati&repository=ambientika-plus&category=integration)

Copy the custom_components/ambientika directory of this repository as config/custom_components/ambientika in your Home Assistant installation.

Restart Home Assistant

Add the „Ambientika for Home Assistant“ integration via HA Settings > 'Devices and Services' > 'Integrations'

## Configuration is done in the UI

<!---->

## Contributions are welcome!

If you want to contribute to this please read the [Contribution guidelines](CONTRIBUTING.md)

***


