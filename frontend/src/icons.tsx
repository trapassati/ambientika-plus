/** Material Design Icons (Apache 2.0, pictogrammers.com). Only the icons used are bundled. */
export {
  mdiMenu,
  mdiRefresh,
  mdiPower,
  mdiThermometer,
  mdiWaterOff,
  mdiWaterPercent,
  mdiAirFilter,
  mdiWeatherNight,
  mdiWeatherSunny,
  mdiAlert,
  mdiOpenInNew,
  mdiFan,
  mdiWater,
  mdiCloudOffOutline,
} from "@mdi/js";

export function Icon({ path, size = 24, className }: { path: string; size?: number; className?: string }) {
  return (
    <svg
      className={`ak-icon ${className ?? ""}`}
      viewBox="0 0 24 24"
      width={size}
      height={size}
      aria-hidden="true"
    >
      <path d={path} fill="currentColor" />
    </svg>
  );
}
