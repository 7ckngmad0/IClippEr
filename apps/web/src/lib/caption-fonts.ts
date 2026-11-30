import { Bebas_Neue, Inter, Montserrat, Poppins, Roboto_Slab } from "next/font/google";

// Fonts offered for captions. Self-hosted by next/font and only loaded on pages
// that render captions. The export renderer ships the same font files.
const montserrat = Montserrat({ subsets: ["latin"], weight: ["600", "800", "900"], variable: "--cap-montserrat" });
const inter = Inter({ subsets: ["latin"], weight: ["600", "800"], variable: "--cap-inter" });
const poppins = Poppins({ subsets: ["latin"], weight: ["600", "800"], variable: "--cap-poppins" });
const bebas = Bebas_Neue({ subsets: ["latin"], weight: "400", variable: "--cap-bebas" });
const robotoSlab = Roboto_Slab({ subsets: ["latin"], weight: ["600", "800"], variable: "--cap-roboto-slab" });

export const captionFontVars = [montserrat, inter, poppins, bebas, robotoSlab].map((f) => f.variable).join(" ");

const FAMILY_VAR: Record<string, string> = {
  Montserrat: "var(--cap-montserrat)",
  Inter: "var(--cap-inter)",
  Poppins: "var(--cap-poppins)",
  "Bebas Neue": "var(--cap-bebas)",
  "Roboto Slab": "var(--cap-roboto-slab)",
};

export const CAPTION_FONTS = Object.keys(FAMILY_VAR);

export function captionFontStack(family: string, fallback: string) {
  return `${FAMILY_VAR[family] ?? family}, ${fallback}`;
}
