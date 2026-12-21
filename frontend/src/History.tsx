import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { gsap } from "gsap";
import { prefersReducedMotion, errorMessage } from "./hooks";
import type { PanelContext } from "./App";
import type { AmbientikaDevice } from "./types";

type Range = "24h" | "7d" | "30d";
const RANGE_HOURS: Record<Range, number> = { "24h": 24, "7d": 24 * 7, "30d": 24 * 30 };
const AIR_LEVELS = ["bad", "poor", "medium", "good", "very_good"];

interface Point {
  t: number;
  v: number;
}

interface Segment {
  from: number;
  to: number;
  level: number;
}

interface Series {
  temperature: Point[];
  humidity: Point[];
  air: Segment[];
}

type HistoryState = { s: string; lu: number; lc?: number };
type StatRow = { start: number; mean: number | null };

export function History({ ctx, devices }: { ctx: PanelContext; devices: AmbientikaDevice[] }) {
  const { hass, t } = ctx;
  const [serial, setSerial] = useState(devices[0].serial_number);
  const [range, setRange] = useState<Range>("24h");
  const [series, setSeries] = useState<Series | null>(null);
  const [error, setError] = useState<string | null>(null);
  const device = devices.find((d) => d.serial_number === serial) ?? devices[0];
  const { temperature, humidity, air_quality } = device.entities;
  // `hass` changes on every state update; the queries only need the latest one.
  const hassRef = useRef(hass);
  hassRef.current = hass;

  useEffect(() => {
    let cancelled = false;
    setSeries(null);
    setError(null);
    const end = new Date();
    const start = new Date(end.getTime() - RANGE_HOURS[range] * 3600_000);
    const measured = [temperature, humidity].filter((id): id is string => !!id);

    const load = async (): Promise<Series> => {
      const result: Series = { temperature: [], humidity: [], air: [] };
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
        const points = (id?: string) =>
          (id && history[id] ? history[id] : [])
            .map((row) => ({ t: (row.lu ?? row.lc ?? 0) * 1000, v: parseFloat(row.s) }))
            .filter((p) => Number.isFinite(p.v));
        if (range === "24h") {
          result.temperature = points(temperature);
          result.humidity = points(humidity);
        }
        if (air_quality && history[air_quality]) {
          const rows = history[air_quality];
          result.air = rows
            .map((row, i) => ({
              from: Math.max((row.lu ?? row.lc ?? 0) * 1000, start.getTime()),
              to: i + 1 < rows.length ? (rows[i + 1].lu ?? 0) * 1000 : end.getTime(),
              level: AIR_LEVELS.indexOf(row.s),
            }))
            .filter((segment) => segment.level >= 0);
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
          types: ["mean"],
        });
        const points = (id?: string) =>
          (id && stats[id] ? stats[id] : [])
            .filter((row) => row.mean != null)
            .map((row) => ({ t: row.start, v: row.mean as number }));
        result.temperature = points(temperature);
        result.humidity = points(humidity);
      }
      return result;
    };

    load()
      .then((result) => !cancelled && setSeries(result))
      .catch((err) => !cancelled && setError(errorMessage(err)));
    return () => {
      cancelled = true;
    };
  }, [range, temperature, humidity, air_quality]);

  const hasSensors = !!(temperature || humidity);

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
        <div className="ak-chip-row">
          {(Object.keys(RANGE_HOURS) as Range[]).map((name) => (
            <button
              key={name}
              className={`ak-pill${range === name ? " is-active" : ""}`}
              onClick={() => setRange(name)}
            >
              {t[`range_${name}`]}
            </button>
          ))}
        </div>
      </div>

      <div className="ak-card ak-chart-card">
        {!hasSensors && <div className="ak-empty">{t.history_disabled}</div>}
        {hasSensors && error && <div className="ak-banner is-error">{error}</div>}
        {hasSensors && !error && !series && <div className="ak-empty">…</div>}
        {hasSensors && series && (
          <Chart
            series={series}
            range={range}
            language={hass.locale?.language ?? hass.language}
            labels={{
              temperature: t.temperature,
              humidity: t.humidity,
              air: t.air_quality,
              empty: t.no_history,
              airLevels: AIR_LEVELS.map((level) => t.air[level]),
            }}
          />
        )}
      </div>
    </div>
  );
}

const H = 300;
const PAD = { top: 16, right: 48, bottom: 28, left: 48 };
const BAND = 14;

function Chart({
  series,
  range,
  language,
  labels,
}: {
  series: Series;
  range: Range;
  language: string;
  labels: { temperature: string; humidity: string; air: string; empty: string; airLevels: string[] };
}) {
  const svgRef = useRef<SVGSVGElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  // Draw at the real width so text keeps its size on any screen.
  const [W, setW] = useState(800);
  useLayoutEffect(() => {
    const element = wrapRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => setW(Math.max(320, Math.round(entry.contentRect.width))));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const all = [...series.temperature, ...series.humidity];
  const end = Date.now();
  const start = end - RANGE_HOURS[range] * 3600_000;
  const plotBottom = H - PAD.bottom - BAND - 8;

  const scale = useMemo(() => {
    const domain = (points: Point[], minSpan: number): [number, number] => {
      if (!points.length) return [0, 4];
      const values = points.map((p) => p.v);
      const lo = Math.min(...values);
      const hi = Math.max(...values);
      // Four equal steps of 1, 2, 5 or 10 so the axis labels are round numbers.
      const step = [1, 2, 5, 10, 20].find((s) => Math.floor(lo / s) * s + 4 * s >= hi && 4 * s >= minSpan) ?? 25;
      const start = Math.floor(lo / step) * step;
      return [start, start + 4 * step];
    };
    return { temp: domain(series.temperature, 4), hum: domain(series.humidity, 8) };
  }, [series]);

  const x = (time: number) => PAD.left + ((time - start) / (end - start)) * (W - PAD.left - PAD.right);
  const y = (value: number, [lo, hi]: [number, number]) =>
    plotBottom - ((value - lo) / (hi - lo || 1)) * (plotBottom - PAD.top);

  const path = (points: Point[], domain: [number, number]) =>
    points
      .map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.v, domain).toFixed(1)}`)
      .join("");

  // Draw the lines in from left to right.
  useLayoutEffect(() => {
    if (!svgRef.current || prefersReducedMotion()) return;
    svgRef.current.querySelectorAll<SVGPathElement>(".ak-line").forEach((line) => {
      const length = line.getTotalLength();
      gsap.fromTo(
        line,
        { strokeDasharray: length, strokeDashoffset: length },
        { strokeDashoffset: 0, duration: 0.9, ease: "power2.inOut", clearProps: "strokeDasharray,strokeDashoffset" },
      );
    });
  }, [series, W]);

  if (!all.length && !series.air.length) return <div className="ak-empty">{labels.empty}</div>;

  const ticks = 5;
  const timeFormat = new Intl.DateTimeFormat(
    language,
    range === "24h" ? { hour: "2-digit", minute: "2-digit" } : { day: "numeric", month: "short" },
  );
  const tooltipFormat = new Intl.DateTimeFormat(language, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

  const nearest = (points: Point[], time: number) => {
    let best: Point | undefined;
    for (const p of points) if (p.t <= time) best = p;
    return best;
  };

  const onMove = (event: React.PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - rect.left) / rect.width) * W;
    if (px < PAD.left || px > W - PAD.right) return setHover(null);
    setHover(start + ((px - PAD.left) / (W - PAD.left - PAD.right)) * (end - start));
  };

  const hoverTemp = hover != null ? nearest(series.temperature, hover) : undefined;
  const hoverHum = hover != null ? nearest(series.humidity, hover) : undefined;

  return (
    <div className="ak-chart" ref={wrapRef}>
      <div className="ak-legend">
        <span className="ak-legend-item is-temp">{labels.temperature}</span>
        <span className="ak-legend-item is-hum">{labels.humidity}</span>
        {series.air.length > 0 && <span className="ak-legend-item is-air">{labels.air}</span>}
      </div>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        className="ak-chart-svg"
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {Array.from({ length: ticks }, (_, i) => {
          const ratio = i / (ticks - 1);
          const yy = PAD.top + ratio * (plotBottom - PAD.top);
          const temp = scale.temp[1] - ratio * (scale.temp[1] - scale.temp[0]);
          const hum = scale.hum[1] - ratio * (scale.hum[1] - scale.hum[0]);
          return (
            <g key={i}>
              <line x1={PAD.left} x2={W - PAD.right} y1={yy} y2={yy} className="ak-grid-line" />
              {series.temperature.length > 0 && (
                <text x={PAD.left - 8} y={yy + 4} className="ak-axis is-temp" textAnchor="end">
                  {Math.round(temp)}°
                </text>
              )}
              {series.humidity.length > 0 && (
                <text x={W - PAD.right + 8} y={yy + 4} className="ak-axis is-hum">
                  {Math.round(hum)}%
                </text>
              )}
            </g>
          );
        })}
        {timeTicks(start, end, range).map((time) => (
          <g key={time}>
            <line x1={x(time)} x2={x(time)} y1={plotBottom} y2={plotBottom + 4} className="ak-grid-line" />
            <text x={x(time)} y={H - 6} className="ak-axis" textAnchor="middle">
              {timeFormat.format(time)}
            </text>
          </g>
        ))}

        {series.air.map((segment, i) => (
          <rect
            key={i}
            x={x(segment.from)}
            width={Math.max(x(segment.to) - x(segment.from), 1)}
            y={plotBottom + 8}
            height={BAND}
            rx={2}
            className={`ak-air-band level-${segment.level}`}
          >
            <title>{labels.airLevels[segment.level]}</title>
          </rect>
        ))}

        {series.humidity.length > 0 && <path d={path(series.humidity, scale.hum)} className="ak-line is-hum" />}
        {series.temperature.length > 0 && <path d={path(series.temperature, scale.temp)} className="ak-line is-temp" />}

        {hover != null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={plotBottom} className="ak-crosshair" />
            {hoverTemp && <circle cx={x(hover)} cy={y(hoverTemp.v, scale.temp)} r={4} className="ak-dot is-temp" />}
            {hoverHum && <circle cx={x(hover)} cy={y(hoverHum.v, scale.hum)} r={4} className="ak-dot is-hum" />}
          </g>
        )}
      </svg>
      {hover != null && (hoverTemp || hoverHum) && (
        <div className="ak-tooltip" style={{ left: `${((x(hover) / W) * 100).toFixed(2)}%` }}>
          <div className="ak-muted ak-small">{tooltipFormat.format(hover)}</div>
          {hoverTemp && <div className="is-temp">{hoverTemp.v.toFixed(1)} °C</div>}
          {hoverHum && <div className="is-hum">{hoverHum.v.toFixed(0)} %</div>}
        </div>
      )}
    </div>
  );
}

/** Round tick times: every 4 hours, every day or every 5 days. */
function timeTicks(start: number, end: number, range: Range): number[] {
  const ticks: number[] = [];
  const first = new Date(start);
  first.setMinutes(0, 0, 0);
  if (range === "24h") {
    first.setHours(first.getHours() + (4 - (first.getHours() % 4)));
    for (let t = first.getTime(); t < end; t += 4 * 3600_000) ticks.push(t);
    return ticks;
  }
  const stepDays = range === "7d" ? 1 : 5;
  first.setHours(0);
  first.setDate(first.getDate() + 1);
  for (const d = first; d.getTime() < end; d.setDate(d.getDate() + stepDays)) ticks.push(d.getTime());
  return ticks;
}
