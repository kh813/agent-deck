import { describe, expect, it } from "vitest";
import { Terminal } from "@xterm/xterm";
import { UnicodeGraphemesAddon } from "@xterm/addon-unicode-graphemes";

function graphemeTerminal(cols = 80): Terminal {
  const term = new Terminal({ cols, rows: 5, allowProposedApi: true });
  term.loadAddon(new UnicodeGraphemesAddon());
  return term;
}

function cursorXAfter(term: Terminal, text: string): Promise<number> {
  return new Promise((resolve) =>
    term.write("\x1b[2J\x1b[H" + text, () => resolve(term.buffer.active.cursorX)),
  );
}

describe("xterm.js UnicodeGraphemesAddon", () => {
  it("throws when loaded without allowProposedApi", () => {
    const term = new Terminal({ allowProposedApi: false });
    expect(() => term.loadAddon(new UnicodeGraphemesAddon())).toThrow(
      "You must set the allowProposedApi option to true to use proposed API",
    );
  });

  it("activates grapheme-aware widths on load", () => {
    expect(graphemeTerminal().unicode.activeVersion).toBe("15-graphemes");
  });

  // Claude Code measures each of these as 2 cells (Bun.stringWidth). With
  // Unicode11Addon xterm counted the ZWJ family as 6 and the skin-toned thumb
  // as 4, so lines containing them ran past the right edge and wrapped.
  it.each([
    ["ZWJ family", "👨‍👩‍👧"],
    ["skin tone", "👍🏻"],
    ["flag", "🇯🇵"],
    ["emoji presentation selector", "⚠️"],
    ["keycap", "1️⃣"],
    ["wide emoji", "📷"],
    ["CJK", "日"],
  ])("counts a %s as 2 cells", async (_label, text) => {
    expect(await cursorXAfter(graphemeTerminal(), text)).toBe(2);
  });
});
