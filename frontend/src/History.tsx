import { useEffect, useRef, useState } from "react";
import { Chart } from "./Chart";
import { AIR_LEVELS, HOUR, resample, type ChartData, type Reading } from "./chart-data";
import { errorMessage } from "./hooks";
import { Segmented } from "./Segmented";
import type { PanelContext } from "./App";
import type { AmbientikaDevice } from "./types";

type Range = "24h" | "7d" | "30d";
const RANGE_HOURS: Record<Range, number> = { "24h": 24, "7d": 24 * 7, "30d": 24 * 30 };

/** Spacing of the drawn points and width of the average around each, in ms. */
const RESOLUTION: Record<Range, { step: number; window: number }> = {
  "24h": { step: HOUR / 12, window: HOUR / 2 },
  "7d": { step: HOUR, window: 2 * HOUR },
  "30d": { step: 3 * HOUR, window: 6 * HOUR },
};

type HistoryState = { s: string; lu: number; lc?: number };
type StatRow = { start: number; mean: number | null; min: number | null; max: number | null };

export function History({ ctx, devices }: { ctx: PanelContext; devices: AmbientikaDevice[] }) {
  const { hass, t } = ctx;
  const [serial, setSerial] = useState(devices[0].serial_number);
  const [range, setRange] = useState<Range>("24h");
  const [chart, setChart] = useState<ChartData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const device = devices.find((d) => d.serial_number === serial) ?? devices[0];
  const { temperature, humidity, air_quality } = device.entities;
  // `hass` changes on every state update; the queries only need the latest one.
  const hassRef = useRef(hass);
  hassRef.current = hass;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    const end = new Date();
    const start = new Date(end.getTime() - RANGE_HOURS[range] * HOUR);
    const measured = [temperature, humidity].filter((id): id is string => !!id);

    const load = async (): Promise<ChartData> => {
      const readings: Record<string, Reading[]> = {};
      const historyIds = [...(range === "24h" ? measured : []), ...(air_quality ? [air_quality] : [])];

      if (historyIds.length) {
        const history = await hassRef.current.callWS<Record<string, HistoryState[]>>({
          type: "history/history_during_period",
          start_time: start.toISOString(),
          end_time: end.toISOString(),
          entity_ids: historyIds,
          minimal_response: true,
          no_attributes: true,
          significant_changes_only: false,
        });
        for (const id of historyIds) {
          readings[id] = (history[id] ?? []).map((row) => {
            const value = id === air_quality ? AIR_LEVELS.indexOf(row.s) : parseFloat(row.s);
            const valid = Number.isFinite(value) && !(id === air_quality && value < 0);
            // An unavailable device leaves a gap in the chart.
            return { t: (row.lu ?? row.lc ?? 0) * 1000, value: valid ? { mean: value, min: value, max: value } : null };
          });
        }
      }

      if (range !== "24h" && measured.length) {
        // Long ranges use the hourly statistics, which the recorder keeps for good.
        const stats = await hassRef.current.callWS<Record<string, StatRow[]>>({
          type: "recorder/statistics_during_period",
          start_time: start.toISOString(),
          end_time: end.toISOString(),
          statistic_ids: measured,
          period: "hour",
          types: ["mean", "min", "max"],
        });
        for (const id of measured) {
          const rows = (stats[id] ?? []).filter((row) => row.mean != null);
          readings[id] = rows.flatMap((row, i) => {
            const mean = row.mean as number;
            const reading: Reading = { t: row.start, value: { mean, min: row.min ?? mean, max: row.max ?? mean } };
            const next = rows[i + 1]?.start;
            // Hours without statistics are a gap, not a flat line.
            return next === row.start + HOUR ? [reading] : [reading, { t: row.start + HOUR, value: null }];
          });
        }
      }

      const { step, window } = RESOLUTION[range];
      const span = { start: start.getTime(), end: end.getTime(), step };
      const series = (id: string | undefined) => (id ? resample(readings[id] ?? [], span, window) : []);
      return {
        ...span,
        range,
        temperature: series(temperature),
        humidity: series(humidity),
        air: series(air_quality),
      };
    };

    load()
      .then((result) => !cancelled && setChart(result))
      .catch((err) => !cancelled && setError(errorMessage(err)))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [range, temperature, humidity, air_quality]);

  const hasSensors = !!(temperature || humidity);
  const isEmpty = !chart?.temperature.length && !chart?.humidity.length && !chart?.air.length;

  return (
    <div className="ak-history">
      <div className="ak-history-controls">
        <div className="ak-chip-row" role="tablist">
          {devices.map((d) => (
            <button
              key={d.serial_number}
              className={`ak-pill${d.serial_number === serial ? " is-active" : ""}`}
              onClick={() => setSerial(d.serial_number)}
            >
              {d.name}
            </button>
          ))}
        </div>
        <Segmented
          options={(Object.keys(RANGE_HOURS) as Range[]).map((name) => ({ value: name, label: t[`range_${name}`] }))}
          value={range}
          onChange={(value) => setRange(value as Range)}
        />
      </div>

      <div className="ak-card ak-chart-card">
        {!hasSensors && <div className="ak-empty">{t.history_disabled}</div>}
        {hasSensors && error && <div className="ak-banner is-error">{error}</div>}
        {hasSensors && !error && !chart && <div className="ak-empty">{t.loading}</div>}
        {hasSensors && !error && chart && isEmpty && <div className="ak-empty">{t.no_history}</div>}
        {hasSensors && !error && chart && !isEmpty && (
          <Chart data={chart} loading={loading} language={hass.locale?.language ?? hass.language} t={t} />
        )}
      </div>
    </div>
  );
}
