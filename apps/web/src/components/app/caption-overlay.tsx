"use client";

import { motion } from "framer-motion";
import { useMemo } from "react";
import type { ClipEditState, Word } from "@/lib/api";
import { captionFontStack, captionFontVars } from "@/lib/caption-fonts";
import { getCaptionStyle } from "@/lib/caption-styles";

// Keyword → emoji map for the optional emoji captions. The backend uses the same
// table, with LLM-suggested emoji taking precedence once available (Phase 5).
const EMOJI: Record<string, string> = {
  no: "😱", way: "🤯", done: "😤", money: "💰", dollars: "💸", million: "💸", laugh: "😂", cat: "🐱",
  fire: "🔥", win: "🏆", diamond: "💎", trap: "⚠️", love: "❤️", crazy: "🤪", die: "💀", kills: "💀",
  lie: "🤥", friend: "🤝", hp: "❤️‍🩹", retention: "📈", revenue: "📊", oh: "😳", perfect: "👌",
};

export interface CaptionGroup {
  words: (Word & { index: number })[];
  start: number;
  end: number;
}

/** Split words into on-screen lines: max N words, break on sentence ends and long pauses. */
export function groupWords(words: Word[], perLine: number, overrides: Record<number, string> = {}): CaptionGroup[] {
  const groups: CaptionGroup[] = [];
  let cur: CaptionGroup | null = null;
  words.forEach((w, index) => {
    const text = overrides[index] ?? w.w;
    if (!text.trim()) return;
    const prev = cur?.words[cur.words.length - 1];
    const brk = !cur || cur.words.length >= perLine || (prev && (/[.!?]$/.test(prev.w) || w.s - prev.e > 0.6));
    if (brk) {
      cur = { words: [], start: w.s, end: w.e };
      groups.push(cur);
    }
    cur!.words.push({ ...w, w: text, index });
    cur!.end = w.e;
  });
  return groups;
}

export function CaptionOverlay({ words, time, edit, scale }: { words: Word[]; time: number; edit: ClipEditState; scale: number }) {
  const style = getCaptionStyle(edit.captionStyleId);
  const groups = useMemo(() => groupWords(words, style.wordsPerLine, edit.wordOverrides), [words, style.wordsPerLine, edit.wordOverrides]);
  const group = groups.find((g) => time >= g.start - 0.05 && time <= g.end + 0.25);
  if (!edit.captionsEnabled || !group) return null;

  const fontSize = edit.captionSize * scale;
  const highlight = edit.highlightColor || style.highlightColor;
  const emoji = edit.emojis ? group.words.map((w) => EMOJI[w.w.toLowerCase().replace(/[^a-z]/g, "")]).find(Boolean) : undefined;
  const pos = { top: "12%", middle: "45%", bottom: "72%" }[edit.captionPosition];
  const stroke = style.strokeWidth * scale;

  return (
    <div className={`pointer-events-none absolute inset-x-[6%] flex flex-col items-center text-center ${captionFontVars}`} style={{ top: pos }}>
      {emoji && (
        <motion.span key={`e-${group.start}`} initial={{ scale: 0, rotate: -20 }} animate={{ scale: 1, rotate: 0 }} style={{ fontSize: fontSize * 1.1 }}>
          {emoji}
        </motion.span>
      )}
      <motion.div
        key={group.start}
        initial={style.animation === "fade" ? { opacity: 0 } : { opacity: 0, y: 6, scale: 0.96 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.14 }}
        className="flex flex-wrap justify-center gap-x-[0.32em] leading-[1.15]"
        style={{
          fontFamily: captionFontStack(edit.fontFamily, style.fontFamily),
          fontWeight: style.fontWeight,
          fontSize,
          textTransform: style.uppercase ? "uppercase" : "none",
          color: edit.captionColor || style.color,
          WebkitTextStroke: stroke ? `${stroke}px ${style.strokeColor}` : undefined,
          paintOrder: "stroke fill",
          textShadow: style.shadow ? `0 ${2 * scale}px ${8 * scale}px rgba(0,0,0,.6)` : undefined,
        }}
      >
        {group.words.map((w) => {
          const active = time >= w.s && time < w.e + 0.05;
          const spoken = time >= w.s;
          const color =
            style.animation === "karaoke" ? (spoken ? highlight : undefined) : active && style.animation !== "fade" ? highlight : undefined;
          return (
            <motion.span
              key={w.index}
              animate={{
                scale: active && (style.animation === "pop" || style.animation === "bounce") ? 1.12 : 1,
                y: active && style.animation === "bounce" ? -fontSize * 0.12 : 0,
              }}
              transition={{ type: "spring", stiffness: 600, damping: 22 }}
              className="inline-block rounded-[0.18em] px-[0.06em]"
              style={{
                color,
                background: active && style.animation === "box" ? style.boxColor : undefined,
                WebkitTextStroke: active && style.animation === "box" ? "0px" : undefined,
              }}
            >
              {w.w}
            </motion.span>
          );
        })}
      </motion.div>
    </div>
  );
}
