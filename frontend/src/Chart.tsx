import { useId, useLayoutEffect, useRef, useState } from "react";
import { gsap } from "gsap";
import {
  AIR_LEVELS,
  axisTicks,
  curve,
  stretches,
  summary,
  timeTicks,
  type ChartData,
  type Series,
} from "./chart-data";
import { formatNumber, prefersReducedMotion } from "./hooks";
import { Icon, mdiAirFilter, mdiThermometer, mdiWaterPercent } from "./icons";
import type { Strings } from "./i18n";

const HEIGHT = 150;
const PAD = { top: 10, right: 10, bottom: 8, left: 44 };

/**
 * Temperature, humidity and air quality, one above the other on the same time
 * axis. Each has its own scale, so lines never cross by accident.
 */
export function Chart({
  data,
  loading,
  language,
  t,
}: {
  data: ChartData;
  loading: boolean;
  language: string;
  t: Strings;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState<number | null>(null);
  // Draw at the real width so text keeps its size on any screen.
  const [width, setWidth] = useState(800);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(260, Math.round(entry.contentRect.width))));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);

  // Uncover the plots from left to right when new data arrives.
  useLayoutEffect(() => {
    setActive(null);
    if (!ref.current || prefersReducedMotion()) return;
    const tween = gsap.fromTo(
      ref.current.querySelectorAll(".ak-plot-data"),
      { clipPath: "inset(0% 100% 0% 0%)" },
      { clipPath: "inset(0% 0% 0% 0%)", duration: 1.1, ease: "power2.inOut", stagger: 0.12, clearProps: "clipPath" },
    );
    return () => {
      tween.revert();
    };
  }, [data]);

  const { start, end, step, range } = data;
  // Whole-degree readings over a single day make a blocky band, so only the
  // longer ranges show the spread.
  const spread = range !== "24h";
  const count = Math.floor((end - start) / step) + 1;

  const plotWidth = width - PAD.left - PAD.right;
  const x = (time: number) => PAD.left + ((time - start) / (end - start)) * plotWidth;
  const at = (index: number) => x(start + index * step);

  const labelFormat = new Intl.DateTimeFormat(
    language,
    range === "24h"
      ? { hour: "2-digit", minute: "2-digit" }
      : range === "7d"
        ? { weekday: "short", day: "numeric" }
        : { day: "numeric", month: "short" },
  );
  const tooltipFormat = new Intl.DateTimeFormat(language, {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
  // Keep the first and last labels inside the chart, and skip every other day
  // where they would touch.
  const ticks = timeTicks(start, end, range)
    .filter((time) => x(time) > PAD.left + 14 && x(time) < width - 20)
    .filter((_, i, all) => plotWidth / all.length > 48 || i % 2 === 0);

  const pick = (clientX: number) => {
    const left = ref.current!.getBoundingClientRect().left;
    const time = start + ((clientX - left - PAD.left) / plotWidth) * (end - start);
    setActive(Math.min(count - 1, Math.max(0, Math.round((time - start) / step))));
  };
  const onKeyDown = (event: React.KeyboardEvent) => {
    const move = { ArrowLeft: -1, ArrowRight: 1, PageUp: -12, PageDown: 12 }[event.key];
    if (event.key === "Escape") setActive(null);
    if (!move) return;
    event.preventDefault();
    setActive((current) => Math.min(count - 1, Math.max(0, (current ?? count - 1) + move)));
  };

  const activeTemp = active != null ? data.temperature[active] : null;
  const activeHum = active != null ? data.humidity[active] : null;
  const activeAir = active != null ? data.air[active] : null;
  const temp = (value: number) => `${formatNumber(value, 1, language)} °C`;
  const hum = (value: number) => `${formatNumber(value, 0, language)}%`;
  const tooltipX = active != null ? at(active) : 0;

  return (
    <div
      className={`ak-chart${loading ? " is-loading" : ""}`}
      ref={ref}
      tabIndex={0}
      role="group"
      aria-label={t.tab_history}
      onPointerMove={(event) => pick(event.clientX)}
      onPointerDown={(event) => pick(event.clientX)}
      onPointerLeave={() => setActive(null)}
      onBlur={() => setActive(null)}
      onKeyDown={onKeyDown}
    >
      {data.temperature.length > 0 && (
        <Plot kind="temp" label={t.temperature} series={data.temperature} unit="°" show={temp} {...{ at, width, ticks, x, active, t, spread }} />
      )}
      {data.humidity.length > 0 && (
        <Plot kind="hum" label={t.humidity} series={data.humidity} unit="%" show={hum} {...{ at, width, ticks, x, active, t, spread }} />
      )}
      {data.air.length > 0 && <AirBand series={data.air} {...{ at, width, active, t }} />}

      <svg className="ak-time-axis" width={width} height={20} aria-hidden="true">
        {ticks.map((time) => (
          <text key={time} x={x(time)} y={14} className="ak-axis" textAnchor="middle">
            {labelFormat.format(time)}
          </text>
        ))}
      </svg>
      <p className="ak-chart-note">{spread ? t.chart_note_spread : t.chart_note}</p>

      {active != null && (
        <div
          className="ak-tooltip"
          role="status"
          style={tooltipX > width / 2 ? { right: width - tooltipX + 12 } : { left: tooltipX + 12 }}
        >
          <div className="ak-tooltip-time">{tooltipFormat.format(start + active * step)}</div>
          {activeTemp && <TooltipRow kind="temp" label={t.temperature} value={temp(activeTemp.mean)} />}
          {activeHum && <TooltipRow kind="hum" label={t.humidity} value={hum(activeHum.mean)} />}
          {activeAir && (
            <TooltipRow
              kind={`air-${Math.round(activeAir.mean)}`}
              label={t.air_quality}
              value={t.air[AIR_LEVELS[Math.round(activeAir.mean)]]}
            />
          )}
          {!activeTemp && !activeHum && !activeAir && "—"}
        </div>
      )}
    </div>
  );
}

function TooltipRow({ kind, label, value }: { kind: string; label: string; value: string }) {
  return (
    <div className="ak-tooltip-row">
      <span className={`ak-key is-${kind}`} />
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

interface Shared {
  at: (index: number) => number;
  width: number;
  active: number | null;
  t: Strings;
}

function Plot({
  kind,
  label,
  series,
  unit,
  show,
  at,
  width,
  ticks,
  x,
  active,
  t,
  spread,
}: Shared & {
  kind: "temp" | "hum";
  label: string;
  series: Series;
  unit: string;
  show: (value: number) => string;
  ticks: number[];
  x: (time: number) => number;
  /** Shade from the lowest to the highest reading instead of down to the axis. */
  spread: boolean;
}) {
  const id = useId();
  const stats = summary(series)!;
  const axis = axisTicks(stats.min, stats.max);
  const [lo, hi] = [axis[0], axis[axis.length - 1]];
  const bottom = HEIGHT - PAD.bottom;
  const y = (value: number) => bottom - ((value - lo) / (hi - lo)) * (bottom - PAD.top);
  const point = active != null ? series[active] : null;
  const lastIndex = series.reduce((found, value, i) => (value ? i : found), 0);
  const last = series[lastIndex]!;

  return (
    <section className={`ak-plot is-${kind}`}>
      <header className="ak-plot-header">
        <Icon path={kind === "temp" ? mdiThermometer : mdiWaterPercent} size={20} className={`is-${kind}`} />
        <h3>{label}</h3>
        <dl>
          {(["min", "avg", "max"] as const).map((name) => (
            <div key={name}>
              <dt>{t[`stat_${name}`]}</dt>
              <dd>{show(name === "avg" ? stats.mean : stats[name])}</dd>
            </div>
          ))}
        </dl>
      </header>
      <svg width={width} height={HEIGHT} aria-hidden="true">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="currentColor" stopOpacity="0.22" />
            <stop offset="1" stopColor="currentColor" stopOpacity="0" />
          </linearGradient>
        </defs>
        {axis.map((value) => (
          <g key={value}>
            <line x1={PAD.left} x2={width - PAD.right} y1={y(value)} y2={y(value)} className="ak-grid-line" />
            <text x={PAD.left - 10} y={y(value)} className="ak-axis" textAnchor="end" dominantBaseline="central">
              {value}
              {unit}
            </text>
          </g>
        ))}
        {ticks.map((time) => (
          <line key={time} x1={x(time)} x2={x(time)} y1={bottom} y2={bottom + 4} className="ak-grid-line" />
        ))}
        <g className="ak-plot-data">
          {/* Gives the group the size of the plot, for the reveal. */}
          <rect width={width} height={HEIGHT} fill="none" />
          {stretches(series).map(({ from, items }) => {
            const line = items.map((value, i): [number, number] => [at(from + i), y(value.mean)]);
            const top = items.map((value, i): [number, number] => [at(from + i), y(value.max)]);
            const under = items.map((value, i): [number, number] => [at(from + i), y(value.min)]).reverse();
            const [x0, x1] = [line[0][0], line[line.length - 1][0]];
            if (items.length === 1) return <circle key={from} cx={x0} cy={line[0][1]} r={1.5} fill="currentColor" />;
            return (
              <g key={from}>
                {spread ? (
                  <path d={`M${top[0]}${curve(top)}L${under[0]}${curve(under)}Z`} className="ak-spread" />
                ) : (
                  <path d={`M${line[0]}${curve(line)}L${x1},${bottom}L${x0},${bottom}Z`} fill={`url(#${id})`} />
                )}
                <path d={`M${line[0]}${curve(line)}`} className="ak-line" />
              </g>
            );
          })}
          <circle cx={at(lastIndex)} cy={y(last.mean)} r={4} className="ak-dot" />
        </g>
        {active != null && (
          <line x1={at(active)} x2={at(active)} y1={PAD.top} y2={HEIGHT} className="ak-crosshair" />
        )}
        {active != null && point && <circle cx={at(active)} cy={y(point.mean)} r={5} className="ak-dot" />}
      </svg>
    </section>
  );
}

function AirBand({ series, at, width, active, t }: Shared & { series: Series }) {
  const levels = series.map((value) => (value ? Math.round(value.mean) : null));
  const half = (at(1) - at(0)) / 2;
  const [left, right] = [PAD.left, width - PAD.right];
  const blocks: { level: number; from: number; to: number }[] = [];
  levels.forEach((level, i) => {
    if (level === null) return;
    if (i > 0 && levels[i - 1] === level) blocks[blocks.length - 1].to = i;
    else blocks.push({ level, from: i, to: i });
  });
  const present = [...new Set(blocks.map((block) => block.level))].sort((a, b) => b - a);

  return (
    <section className="ak-plot">
      <header className="ak-plot-header">
        <Icon path={mdiAirFilter} size={20} />
        <h3>{t.air_quality}</h3>
        <ul>
          {present.map((level) => (
            <li key={level}>
              <span className={`ak-key is-air-${level}`} />
              {t.air[AIR_LEVELS[level]]}
            </li>
          ))}
        </ul>
      </header>
      <svg width={width} height={28} aria-hidden="true">
        <g className="ak-plot-data">
          <rect width={width} height={28} fill="none" />
          {blocks.map(({ level, from, to }) => {
            const x0 = Math.max(left, at(from) - half);
            const x1 = Math.min(right, at(to) + half);
            return (
              <rect
                key={from}
                x={x0}
                y={8}
                width={Math.max(x1 - x0 - 1.5, 1)}
                height={12}
                rx={Math.min(4, (x1 - x0) / 3)}
                className={`ak-air-band level-${level}`}
              />
            );
          })}
        </g>
        {active != null && <line x1={at(active)} x2={at(active)} y1={0} y2={28} className="ak-crosshair" />}
      </svg>
    </section>
  );
}
