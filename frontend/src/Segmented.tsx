import { useLayoutEffect, useRef } from "react";
import { gsap } from "gsap";
import { prefersReducedMotion } from "./hooks";

/** One choice out of a few, like the control Home Assistant uses in its tiles. */
export function Segmented({
  options,
  value,
  disabled,
  onChange,
}: {
  options: { value: string; label: string }[];
  value: string | undefined;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const thumbRef = useRef<HTMLSpanElement>(null);
  const shown = useRef(false);
  const index = options.findIndex((option) => option.value === value);

  // The highlight slides to the selected option. It is placed in percent, so it
  // stays right when the card is resized.
  useLayoutEffect(() => {
    const thumb = thumbRef.current;
    if (!thumb) return;
    const slide = shown.current && index >= 0 && !prefersReducedMotion();
    shown.current = index >= 0;
    const place = index >= 0 ? { xPercent: index * 100, autoAlpha: 1 } : { autoAlpha: 0 };
    gsap.to(thumb, { ...place, duration: slide ? 0.4 : 0, ease: "power3.out", overwrite: true });
  }, [index]);

  return (
    <div className={`ak-seg${disabled ? " is-disabled" : ""}`} role="radiogroup">
      <span className="ak-seg-thumb" ref={thumbRef} style={{ width: `${100 / options.length}%` }} />
      {options.map((option) => (
        <button
          key={option.value}
          role="radio"
          aria-checked={option.value === value}
          className={`ak-seg-option${option.value === value ? " is-active" : ""}`}
          disabled={disabled}
          onClick={() => option.value !== value && onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}
