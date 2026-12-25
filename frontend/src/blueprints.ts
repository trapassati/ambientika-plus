import afterShower from "../../blueprints/automation/ambientika/after_shower.yaml?raw";
import dryRoom from "../../blueprints/automation/ambientika/dry_room.yaml?raw";
import nightMode from "../../blueprints/automation/ambientika/night_mode.yaml?raw";
import openWindows from "../../blueprints/automation/ambientika/open_windows.yaml?raw";
import windowOpen from "../../blueprints/automation/ambientika/window_open.yaml?raw";
import definitions from "./automations.json";
import type { Hass } from "./types";

/**
 * The ready-made automations. The blueprints travel inside this bundle, so
 * the panel can install them without the internet; the form of each one is
 * described in automations.json, which a test compares with the blueprints.
 */
export type Kind = keyof typeof definitions;

export interface Field {
  key: string;
  type: "units" | "entity" | "entities" | "time" | "number" | "mode" | "fan" | "text";
  default?: string | number;
  options?: string[];
  domains?: string[];
  classes?: string[];
  min?: number;
  max?: number;
  unit?: string;
  /** May be left empty. */
  optional?: boolean;
  /** Shown under "More options". */
  more?: boolean;
}

export const FIELDS = definitions as Record<Kind, Field[]>;
export const KINDS = Object.keys(definitions) as Kind[];

const YAML: Record<Kind, string> = {
  dry_room: dryRoom,
  open_windows: openWindows,
  window_open: windowOpen,
  after_shower: afterShower,
  night_mode: nightMode,
};

export type Installed = Record<string, { metadata?: { source_url?: string }; error?: string }>;

/** Where the panel keeps its own copy, apart from the ones imported by hand. */
export const ownPath = (kind: Kind) => `ambientika/${kind}.yaml`;

/** The kind of a blueprint: the panel's copy or one imported from GitHub. */
export function kindOf(path: string): Kind | undefined {
  return KINDS.find((kind) => path === ownPath(kind) || path === `trapassati/${kind}.yaml`);
}

/** The address ends with a mark of the content, to notice a newer version. */
function sourceUrl(kind: Kind): string {
  let hash = 0x811c9dc5;
  for (const char of YAML[kind]) hash = Math.imul(hash ^ char.codePointAt(0)!, 0x01000193);
  return `https://github.com/trapassati/ambientika-plus/blob/main/blueprints/automation/ambientika/${kind}.yaml#${(hash >>> 0).toString(16)}`;
}

export const listBlueprints = (hass: Hass) =>
  hass.callWS<Installed>({ type: "blueprint/list", domain: "automation" });

export function isOutdated(installed: Installed, kind: Kind): boolean {
  const own = installed[ownPath(kind)];
  return !!own && own.metadata?.source_url !== sourceUrl(kind);
}

/** Writes the panel's copy of a blueprint if it is missing or outdated. */
export async function installBlueprint(hass: Hass, installed: Installed, kind: Kind): Promise<void> {
  if (installed[ownPath(kind)] && !isOutdated(installed, kind)) return;
  await hass.callWS({
    type: "blueprint/save",
    domain: "automation",
    path: ownPath(kind),
    yaml: YAML[kind],
    source_url: sourceUrl(kind),
    allow_override: true,
  });
}
