/** WebGL materials use the same opaque sRGB values as dynamis.css. */
export type Ground = "dark" | "light";

export interface Palette {
  readonly ground: string;
  readonly stage: string;
  readonly panel: string;
  readonly line: string;
  readonly line2: string;
  readonly ink: string;
  readonly ink3: string;
  readonly ink4: string;
  readonly bone: string;
  readonly boneShade: string;
  readonly steel: string;
  readonly sole: string;
  readonly sanguine: string;
  readonly lapis: string;
  readonly verdigris: string;
  readonly gold: string;
  readonly ochre: string;
  readonly vermilion: string;
  /** Opacity of the athlete's floor shadow on this ground. */
  readonly shadowOpacity: number;
  /** The anatomical figure: skin and its garments (presentation only). */
  readonly figure: {
    readonly skin: string;
    readonly shirt: string;
    readonly shorts: string;
    readonly shoe: string;
    readonly outsole: string;
    readonly hair: string;
  };
}

export const PALETTES: Readonly<Record<Ground, Palette>> = {
  dark: {
    ground: "#121214",
    stage: "#18181a",
    panel: "#1d1d20",
    line: "#2f2f34",
    line2: "#44444a",
    ink: "#f3f3f0",
    ink3: "#a0a0a4",
    ink4: "#6a6a70",
    bone: "#c8c8c9",
    boneShade: "#6a6a70",
    steel: "#a0a0a4",
    sole: "#44444a",
    sanguine: "#ff6b35",
    lapis: "#9a8fff",
    verdigris: "#e88ade",
    gold: "#ff6b35",
    ochre: "#c8c8c9",
    vermilion: "#ff7099",
    shadowOpacity: 0.45,
    figure: {
      skin: "#C8A283",
      shirt: "#3D4A5C",
      shorts: "#24272E",
      shoe: "#55565C",
      outsole: "#DCD6C8",
      hair: "#3A2B21",
    },
  },
  light: {
    ground: "#e3e3e0",
    stage: "#efefec",
    panel: "#fbfbf9",
    line: "#cbcbc6",
    line2: "#9a989c",
    ink: "#141316",
    ink3: "#5b595f",
    ink4: "#9a989c",
    bone: "#cbcbc6",
    boneShade: "#9a989c",
    steel: "#5b595f",
    sole: "#454349",
    sanguine: "#ee4408",
    lapis: "#4536d9",
    verdigris: "#94338c",
    gold: "#ee4408",
    ochre: "#454349",
    vermilion: "#a30f45",
    shadowOpacity: 0.2,
    figure: {
      skin: "#C49C7C",
      shirt: "#34455E",
      shorts: "#262A32",
      shoe: "#4F5157",
      outsole: "#E4DED0",
      hair: "#352619",
    },
  },
};

/** Phase pigments (CSS custom properties), shared by every phase strip and wash. */
export const PHASE_VARIABLES: Readonly<Record<string, string>> = {
  standing: "var(--dy-faint)",
  descent: "var(--dy-iris)",
  bottom: "var(--dy-ember)",
  ascent: "var(--dy-plum)",
  return: "var(--dy-faint)",
};

export function phaseVariable(phase: string): string {
  return PHASE_VARIABLES[phase] ?? "var(--dy-mute)";
}

/** A phase pigment thinned over the ground, for strips and washes that carry text. */
export function phaseWash(phase: string, percent: number): string {
  return `color-mix(in srgb, ${phaseVariable(phase)} ${percent}%, transparent)`;
}
