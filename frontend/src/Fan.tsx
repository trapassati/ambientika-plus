import { useEffect, useId, useLayoutEffect, useRef } from "react";
import { gsap } from "gsap";
import { prefersReducedMotion } from "./hooks";

/**
 * The cloud reports a speed level, not a rotation speed, so these turns per
 * second are chosen to be told apart at a glance without being distracting.
 */
const TURNS_PER_SECOND: Record<string, number> = { night: 0.083, low: 0.167, medium: 0.317, high: 0.533, turbo: 0.8 };
const LEVELS = Object.keys(TURNS_PER_SECOND);

const BLADES = 7;
const HUB = 11;
const TIP = 45;

/** One swept blade, drawn from the hub to the tip around (60, 60). */
const BLADE = (() => {
  const at = (radius: number, degrees: number) => {
    const angle = (degrees * Math.PI) / 180;
    return `${(60 + radius * Math.sin(angle)).toFixed(2)},${(60 - radius * Math.cos(angle)).toFixed(2)}`;
  };
  return [
    `M${at(HUB - 2, -14)}`,
    `C${at(22, -20)} ${at(34, -8)} ${at(TIP - 2, 12)}`,
    `Q${at(TIP + 1, 16)} ${at(TIP, 21)}`,
    `A${TIP},${TIP} 0 0 1 ${at(TIP, 46)}`,
    `Q${at(TIP - 1, 51)} ${at(TIP - 5, 49)}`,
    `C${at(31, 36)} ${at(21, 26)} ${at(HUB - 2, 30)}`,
    "Z",
  ].join("");
})();

/** A fan that turns at the current speed level and coasts when it changes. */
export function Fan({ on, speed, label }: { on: boolean; speed?: string; label: string }) {
  const id = useId();
  const wrapRef = useRef<HTMLDivElement>(null);
  const rotorRef = useRef<SVGSVGElement>(null);
  const blurRef = useRef<SVGCircleElement>(null);
  const ringRef = useRef<SVGCircleElement>(null);
  const spinRef = useRef<gsap.core.Tween | null>(null);
  // An off-screen or stopped fan is paused, so it costs nothing.
  const visible = useRef(true);
  const stopped = useRef(true);

  // A running device whose level is unknown turns slowly, with an empty ring.
  const turns = on ? TURNS_PER_SECOND[speed ?? ""] ?? TURNS_PER_SECOND.low : 0;
  const level = on ? LEVELS.indexOf(speed ?? "") + 1 : 0;

  // One endless turn per second; the speed is its time scale.
  useLayoutEffect(() => {
    if (!rotorRef.current || !wrapRef.current || prefersReducedMotion()) return;
    const spin = gsap.to(rotorRef.current, { rotation: 360, duration: 1, ease: "none", repeat: -1 });
    spin.timeScale(0.001);
    spinRef.current = spin;
    const observer = new IntersectionObserver((entries) => {
      visible.current = entries[entries.length - 1].isIntersecting;
      spin.paused(!visible.current || stopped.current);
    });
    observer.observe(wrapRef.current);
    return () => {
      observer.disconnect();
      gsap.killTweensOf(spin);
      spin.kill();
      spinRef.current = null;
    };
  }, []);

  useEffect(() => {
    const still = prefersReducedMotion();
    const spin = spinRef.current;
    if (spin) {
      if (turns) stopped.current = false;
      spin.paused(!visible.current || stopped.current);
      gsap.to(spin, {
        timeScale: turns || 0.001,
        // It takes longer to coast to a stop than to pick up speed.
        duration: turns > spin.timeScale() ? 1.6 : 2.6,
        ease: "power2.out",
        overwrite: true,
        onComplete: () => {
          if (turns) return;
          stopped.current = true;
          spin.pause();
        },
      });
    }
    gsap.to(blurRef.current, { opacity: still ? 0 : turns * 0.27, duration: still ? 0 : 1.6, overwrite: true });
    gsap.to(ringRef.current, {
      strokeDashoffset: 100 - (level / LEVELS.length) * 100,
      opacity: level ? 1 : 0,
      duration: still ? 0 : 0.9,
      ease: "power3.out",
      overwrite: true,
    });
  }, [turns, level]);

  return (
    <div className={`ak-fan${on ? " is-on" : ""}`} ref={wrapRef} role="img" aria-label={label}>
      <svg viewBox="0 0 120 120" className="ak-fan-housing" aria-hidden="true">
        <circle cx="60" cy="60" r="56" className="ak-fan-track" />
        <circle
          ref={ringRef}
          cx="60"
          cy="60"
          r="56"
          pathLength={100}
          strokeDasharray="100 100"
          strokeDashoffset={100}
          transform="rotate(-90 60 60)"
          className="ak-fan-ring"
        />
        <circle ref={blurRef} cx="60" cy="60" r={TIP} className="ak-fan-blur" opacity={0} />
      </svg>
      <svg viewBox="0 0 120 120" className="ak-fan-rotor" ref={rotorRef} aria-hidden="true">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="1" y2="0.6">
            <stop offset="0" stopColor="currentColor" stopOpacity="0.95" />
            <stop offset="1" stopColor="currentColor" stopOpacity="0.45" />
          </linearGradient>
        </defs>
        {Array.from({ length: BLADES }, (_, i) => (
          <path key={i} d={BLADE} fill={`url(#${id})`} transform={`rotate(${(i * 360) / BLADES} 60 60)`} />
        ))}
        <circle cx="60" cy="60" r={HUB} className="ak-fan-hub" />
        <circle cx="60" cy="60" r="3.5" fill="currentColor" />
      </svg>
    </div>
  );
}
