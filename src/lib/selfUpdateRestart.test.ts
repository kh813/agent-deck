import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { vi } from "vitest";
import { RESTART_DELAY_MS, decideAfterSelfUpdate, finishSelfUpdateFlow } from "./selfUpdateRestart";

describe("after an agent-deck update", () => {
  it("restarts only when a new version was really installed", async () => {
    expect(await decideAfterSelfUpdate(async () => true)).toBe("restart");
    expect(await decideAfterSelfUpdate(async () => false)).toBe("not-applied");
  });
  it("never restarts when it can't tell", async () => {
    expect(await decideAfterSelfUpdate(async () => { throw new Error("ipc"); })).toBe("not-applied");
  });
  it("leaves a moment to read the message", () => {
    expect(RESTART_DELAY_MS).toBeGreaterThanOrEqual(1000);
    expect(RESTART_DELAY_MS).toBeLessThanOrEqual(5000);
  });
});

describe("update button lock after the update finishes", () => {
  function deps(applied: boolean | Error, restartFails = false) {
    const calls: string[] = [];
    return {
      calls,
      d: {
        applied: async () => { if (applied instanceof Error) throw applied; return applied; },
        wait: async () => { calls.push("wait"); },
        restart: async () => { calls.push("restart"); if (restartFails) throw new Error("dev build"); },
        onRestarting: () => calls.push("restarting"),
        onRestartFailed: () => calls.push("restartFailed"),
        onNotApplied: () => calls.push("notApplied"),
        unlock: vi.fn(() => { calls.push("unlock"); }),
      },
    };
  }

  it("stays locked through a successful restart (no window to click again)", async () => {
    const { d, calls } = deps(true);
    expect(await finishSelfUpdateFlow(d)).toBe("restart");
    expect(d.unlock).not.toHaveBeenCalled();
    expect(calls).toEqual(["restarting", "wait", "restart"]);
  });

  it("unlocks when the relaunch fails", async () => {
    const { d, calls } = deps(true, true);
    await finishSelfUpdateFlow(d);
    expect(calls).toEqual(["restarting", "wait", "restart", "unlock", "restartFailed"]);
  });

  it("unlocks when nothing was installed or it can't tell", async () => {
    for (const applied of [false, new Error("ipc")]) {
      const { d, calls } = deps(applied);
      expect(await finishSelfUpdateFlow(d)).toBe("not-applied");
      expect(calls).toEqual(["unlock", "notApplied"]);
    }
  });
});

describe("App wiring", () => {
  const app = readFileSync(join(__dirname, "..", "App.tsx"), "utf8");
  it("update end -> check -> restart (no 'close and restart' alert on success)", () => {
    const fn = app.slice(app.indexOf("const finishSelfUpdate"), app.indexOf("// Listen to PTY termination"));
    expect(fn).toContain('invoke<boolean>("self_update_applied", { startedAtMs })');
    expect(fn).toContain('invoke("restart_after_update")');
    const restartIdx = fn.indexOf('invoke("restart_after_update")');
    const alertIdx = fn.indexOf("alert(");
    expect(alertIdx).toBeGreaterThan(restartIdx); // alert only in the fallback
    expect(app).toContain("void finishSelfUpdate(selfUpdateStartedAtRef.current);");
    expect(app).toContain("selfUpdateStartedAtRef.current = Date.now();");
    // "error" ends the update session too (Windows: broken pipe)
    expect(app).toMatch(/event\.payload === "error" && isSelfUpdating && selfUpdateActiveRef\.current\)[\s\S]{0,300}finishSelfUpdate\(selfUpdateStartedAtRef\.current\)/);
  });
  it("the update's end doesn't re-enable the button before deciding to restart", () => {
    const listener = app.slice(app.indexOf("// Listen to PTY termination"), app.indexOf("// Poll for install/update completion"));
    const selfUpdateParts = listener.split("selfUpdateActiveRef.current = false;").slice(1);
    expect(selfUpdateParts.length).toBe(2);
    for (const part of selfUpdateParts) {
      const upToFinish = part.slice(0, part.indexOf("finishSelfUpdate("));
      expect(upToFinish).not.toContain("setIsSelfUpdating(false)");
    }
    // Clicking again (or a menu check) while locked does nothing.
    expect(app).toMatch(/const handleUpdateSelf = async \(\) => \{[\s\S]{0,250}if \(selfUpdateLockRef\.current\) return;/);
  });
});
