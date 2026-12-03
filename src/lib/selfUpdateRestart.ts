// What to do when "Update to ..." (self_update.py apply) has finished: the
// Rust side says whether it actually installed a new version (marker files
// written only on success). Then the app restarts into it by itself --
// no "close and restart" instructions, no quit confirmation.

export const RESTART_DELAY_MS = 1500;

export type AfterSelfUpdate = "restart" | "not-applied";

export async function decideAfterSelfUpdate(applied: () => Promise<boolean>): Promise<AfterSelfUpdate> {
  try {
    return (await applied()) ? "restart" : "not-applied";
  } catch {
    // Can't tell -> don't restart under the user unexpectedly.
    return "not-applied";
  }
}

export interface FinishSelfUpdateDeps {
  /** Did self_update.py apply really install a new version? */
  applied: () => Promise<boolean>;
  wait: (ms: number) => Promise<void>;
  /** Relaunch into the new version (exits this process on success). */
  restart: () => Promise<void>;
  onRestarting: () => void;
  onRestartFailed: () => void;
  onNotApplied: () => void;
  /** Re-enable the "Update now" button. */
  unlock: () => void;
}

/**
 * The update has finished: restart into the new version, or say why not.
 * The update button stays disabled all the way through a successful restart
 * -- it used to come back for the RESTART_DELAY_MS before the relaunch, and
 * a click then would start a second update over the one just installed.
 * Only when no restart happens is it unlocked.
 */
export async function finishSelfUpdateFlow(d: FinishSelfUpdateDeps): Promise<AfterSelfUpdate> {
  const outcome = await decideAfterSelfUpdate(d.applied);
  if (outcome === "restart") {
    d.onRestarting();
    await d.wait(RESTART_DELAY_MS);
    try {
      await d.restart();
      return outcome; // the app is exiting; leave the button locked
    } catch {
      d.unlock();
      d.onRestartFailed();
      return outcome;
    }
  }
  d.unlock();
  d.onNotApplied();
  return outcome;
}
