// Caption style presets. The backend ASS renderer (Phase 5) reads the same ids
// and fields, so the browser preview and the burned-in export stay in sync.

export type CaptionAnimation = "pop" | "karaoke" | "box" | "bounce" | "fade" | "none";

export interface CaptionStyle {
  id: string;
  name: string;
  fontFamily: string;
  fontWeight: number;
  uppercase: boolean;
  color: string;
  highlightColor: string;
  strokeColor: string;
  strokeWidth: number; // px at 1080 width
  shadow: boolean;
  animation: CaptionAnimation;
  wordsPerLine: number;
  boxColor?: string;
}

export const CAPTION_STYLES: CaptionStyle[] = [
  {
    id: "bold-pop",
    name: "Bold Pop",
    fontFamily: "Montserrat, Arial Black, sans-serif",
    fontWeight: 900,
    uppercase: true,
    color: "#ffffff",
    highlightColor: "#facc15",
    strokeColor: "#000000",
    strokeWidth: 6,
    shadow: true,
    animation: "pop",
    wordsPerLine: 3,
  },
  {
    id: "karaoke",
    name: "Karaoke",
    fontFamily: "Inter, Arial, sans-serif",
    fontWeight: 800,
    uppercase: false,
    color: "#ffffff",
    highlightColor: "#22d3ee",
    strokeColor: "#000000",
    strokeWidth: 4,
    shadow: true,
    animation: "karaoke",
    wordsPerLine: 5,
  },
  {
    id: "minimal",
    name: "Minimal",
    fontFamily: "Inter, Arial, sans-serif",
    fontWeight: 600,
    uppercase: false,
    color: "#ffffff",
    highlightColor: "#ffffff",
    strokeColor: "#000000",
    strokeWidth: 0,
    shadow: true,
    animation: "fade",
    wordsPerLine: 6,
  },
  {
    id: "boxed",
    name: "Highlight Box",
    fontFamily: "Montserrat, Arial Black, sans-serif",
    fontWeight: 800,
    uppercase: true,
    color: "#ffffff",
    highlightColor: "#ffffff",
    boxColor: "#8b5cf6",
    strokeColor: "#000000",
    strokeWidth: 3,
    shadow: false,
    animation: "box",
    wordsPerLine: 3,
  },
  {
    id: "bounce",
    name: "Bounce",
    fontFamily: "Montserrat, Arial Black, sans-serif",
    fontWeight: 900,
    uppercase: true,
    color: "#ffffff",
    highlightColor: "#4ade80",
    strokeColor: "#000000",
    strokeWidth: 6,
    shadow: true,
    animation: "bounce",
    wordsPerLine: 2,
  },
  {
    id: "neon",
    name: "Neon",
    fontFamily: "Inter, Arial, sans-serif",
    fontWeight: 800,
    uppercase: false,
    color: "#f0abfc",
    highlightColor: "#ffffff",
    strokeColor: "#a21caf",
    strokeWidth: 2,
    shadow: true,
    animation: "pop",
    wordsPerLine: 4,
  },
];

export function getCaptionStyle(id: string): CaptionStyle {
  return CAPTION_STYLES.find((s) => s.id === id) ?? CAPTION_STYLES[0];
}
