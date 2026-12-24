/** Turns recorder readings into evenly spaced points for the history chart. */

export const HOUR = 3600_000;
export const AIR_LEVELS = ["bad", "poor", "medium", "good", "very_good"];

export interface Value {
  mean: number;
  min: number;
  max: number;
}

/** A value that holds from `t` until the next reading. null = unavailable. */
export interface Reading {
  t: number;
  value: Value | null;
}

/** One entry per step from `start`; null where there is no data. */
export type Series = (Value | null)[];

export interface Span {
  start: number;
  end: number;
  step: number;
}

export interface ChartData extends Span {
  range: "24h" | "7d" | "30d";
  temperature: Series;
  humidity: Series;
  air: Series;
  /** g/m³ of water indoors, and outdoors once brought to room temperature. */
  water: Series;
  outdoorWater: Series;
  outdoorTemperature: Series;
  outdoorHumidity: Series;
  modes: ModePeriod[];
}

/** From `start` (ms) until the next period. A null mode is an offline device. */
export interface ModePeriod {
  start: number;
  mode: string | null;
  fan: string | null;
}

/** The mode at a moment, if known. */
export function modeAt(modes: ModePeriod[], time: number): ModePeriod | undefined {
  return modes.filter((period) => period.start <= time).at(-1);
}

/** Modes that move the air in the same way share a color. */
export type ModeGroup = "auto" | "recovery" | "night" | "flow" | "off";

export function modeGroup(mode: string): ModeGroup {
  switch (mode) {
    case "Off":
      return "off";
    case "Night":
      return "night";
    case "ManualHeatRecovery":
      return "recovery";
    case "Expulsion":
    case "TimedExpulsion":
    case "Intake":
    case "MasterSlaveFlow":
    case "SlaveMasterFlow":
      return "flow";
    default:
      return "auto";
  }
}

/** The g/m³ of water in air, once brought to `at` °C. Same as moisture.py. */
export function waterContent(temperature: number, humidity: number, at = temperature): number {
  const saturation = 6.112 * Math.exp((17.62 * temperature) / (243.12 + temperature));
  return (216.7 * saturation * humidity) / 100 / (273.15 + at);
}

/** Water from the averages of each step; its spread would not mean anything. */
export function waterSeries(temperature: Series, humidity: Series, at: Series = temperature): Series {
  return temperature.map((t, i) => {
    const [h, room] = [humidity[i], at[i]];
    if (!t || !h || !room) return null;
    const mean = waterContent(t.mean, Math.min(h.mean, 100), room.mean);
    return { mean, min: mean, max: mean };
  });
}

/**
 * Average the readings in a window around each point, weighted by how long
 * each one lasted. The device reverses its airflow about once a minute, so
 * single readings jump up and down; `min` and `max` keep that spread.
 */
export function resample(readings: Reading[], { start, end, step }: Span, window: number): Series {
  if (!readings.some((reading) => reading.value)) return [];
  const count = Math.floor((end - start) / step) + 1;
  const series: Series = [];
  let first = 0;
  for (let i = 0; i < count; i++) {
    const center = start + i * step;
    const from = Math.max(center - window / 2, start);
    const to = Math.min(center + window / 2, end);
    // Skip the readings that ended before this window.
    while (first + 1 < readings.length && readings[first + 1].t <= from) first++;

    let covered = 0;
    let sum = 0;
    let min = Infinity;
    let max = -Infinity;
    for (let k = first; k < readings.length && readings[k].t < to; k++) {
      const { t, value } = readings[k];
      const lasted = Math.min(readings[k + 1]?.t ?? end, to) - Math.max(t, from);
      if (!value || lasted <= 0) continue;
      covered += lasted;
      sum += value.mean * lasted;
      min = Math.min(min, value.min);
      max = Math.max(max, value.max);
    }
    series.push(covered >= (to - from) / 3 ? { mean: sum / covered, min, max } : null);
  }
  return series;
}

/** Lowest, average and highest value of a series. */
export function summary(series: Series): Value | null {
  const values = series.filter((value) => value !== null);
  if (!values.length) return null;
  return {
    mean: values.reduce((sum, value) => sum + value.mean, 0) / values.length,
    min: Math.min(...values.map((value) => value.min)),
    max: Math.max(...values.map((value) => value.max)),
  };
}

/** Three to five round axis values that enclose the range. */
export function axisTicks(min: number, max: number): number[] {
  for (const step of [1, 2, 5, 10, 20, 50]) {
    const lo = Math.floor(min / step) * step;
    const hi = Math.max(Math.ceil(max / step) * step, lo + 2 * step);
    if ((hi - lo) / step <= 4) {
      return Array.from({ length: (hi - lo) / step + 1 }, (_, i) => lo + i * step);
    }
  }
  return [min, max];
}

type XY = [number, number];

/** Split a series into the stretches that have data. */
export function stretches<T>(items: (T | null)[]): { from: number; items: T[] }[] {
  const result: { from: number; items: T[] }[] = [];
  items.forEach((item, i) => {
    if (item === null) return;
    if (i > 0 && items[i - 1] !== null) result[result.length - 1].items.push(item);
    else result.push({ from: i, items: [item] });
  });
  return result;
}

/** Curve commands through the points that never overshoot a value (monotone cubic). */
export function curve(points: XY[]): string {
  const n = points.length;
  if (n < 2) return "";
  const slope = points.slice(1).map(([x, y], i) => (y - points[i][1]) / (x - points[i][0]));
  const tangent = points.map((_, i) => {
    if (i === 0) return slope[0];
    if (i === n - 1) return slope[n - 2];
    const [a, b] = [slope[i - 1], slope[i]];
    return a * b <= 0 ? 0 : (2 * a * b) / (a + b);
  });
  let path = "";
  for (let i = 0; i < n - 1; i++) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    const third = (x1 - x0) / 3;
    path += `C${[x0 + third, y0 + tangent[i] * third, x1 - third, y1 - tangent[i + 1] * third, x1, y1]
      .map((value) => value.toFixed(1))
      .join(",")}`;
  }
  return path;
}

/** Start times of the labels: every 4 hours, every day or every 5 days. */
export function timeTicks(start: number, end: number, range: ChartData["range"]): number[] {
  const ticks: number[] = [];
  const first = new Date(start);
  first.setMinutes(0, 0, 0);
  if (range === "24h") {
    first.setHours(first.getHours() + (4 - (first.getHours() % 4)));
    for (let t = first.getTime(); t < end; t += 4 * HOUR) ticks.push(t);
    return ticks;
  }
  first.setHours(0);
  first.setDate(first.getDate() + 1);
  for (const d = first; d.getTime() < end; d.setDate(d.getDate() + (range === "7d" ? 1 : 5))) ticks.push(d.getTime());
  return ticks;
}
