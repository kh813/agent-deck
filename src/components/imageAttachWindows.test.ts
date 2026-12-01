// Windows-only rendering regressions of the input bar's 📷 button (reported
// on v0.3.2), checked from source since jsdom can't render fonts.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const src = readFileSync(join(__dirname, "ImageAttachButton.tsx"), "utf8");
const css = readFileSync(join(__dirname, "..", "App.css"), "utf8").replace(/\r\n/g, "\n");

describe("image button on Windows", () => {
  it("every emoji in the button/menu/chips renders in color (emoji presentation by default)", () => {
    // A text-default pictograph (e.g. 🖼 U+1F5BC) without U+FE0F renders as
    // a monochrome Segoe UI Symbol glyph on Windows.
    const code = src.split("\n").filter((l) => !l.trimStart().startsWith("//")).join("\n");
    const pictographs = [...code.matchAll(/\p{Extended_Pictographic}\uFE0F?/gu)].map((m) => m[0]);
    expect(pictographs).toContain("📷");
    for (const p of pictographs) {
      expect(/^\p{Emoji_Presentation}/u.test(p) || p.endsWith("\uFE0F"), `${p} is text-presentation`).toBe(true);
    }
  });

  it("menu items never wrap mid-label (the menu widens instead)", () => {
    const start = css.indexOf(".attach-menu-item {");
    expect(start).toBeGreaterThan(-1);
    expect(css.slice(start, css.indexOf("}", start))).toContain("white-space: nowrap");
  });
});
