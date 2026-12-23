// @vitest-environment jsdom
// Two sessions (tabs) at once: each useChatSession hears only its own
// session's events and sends only to its own session.
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, renderHook } from "@testing-library/react";

type Handler = (e: { payload: unknown }) => void;
const handlers: Record<string, Handler[]> = {};
const invokes: { cmd: string; args: any }[] = [];
const cli: { folder: string | null } = { folder: null }; // a CLI session's folder in conflict

vi.mock("@tauri-apps/api/event", () => ({
  listen: async (name: string, cb: Handler) => {
    (handlers[name] ??= []).push(cb);
    return () => { handlers[name] = (handlers[name] ?? []).filter((h) => h !== cb); };
  },
}));
vi.mock("@tauri-apps/api/core", () => {
  class MockChannel<T = unknown> {
    onmessage: (msg: T) => void;
    constructor(onmessage?: (msg: T) => void) {
      this.onmessage = onmessage ?? (() => {});
    }
  }
  return {
    Channel: MockChannel,
    invoke: async (cmd: string, args: any) => { invokes.push({ cmd, args }); return cmd === "cli_session_using_folder" ? cli.folder : false; },
  };
});
vi.mock("../lib/webClient", () => ({ isTauri: () => true, webClient: { on: () => () => {}, sendAction: () => {} } }));

const { useChatSession } = await import("./useChatSession");

const emit = async (name: string, payload: unknown) => {
  await act(async () => { for (const h of handlers[name] ?? []) h({ payload }); });
};

afterEach(() => { cleanup(); invokes.length = 0; for (const k of Object.keys(handlers)) delete handlers[k]; });

describe("useChatSession with session ids", () => {
  it("doesn't start in a folder a CLI-mode session is using", async () => {
    cli.folder = "/proj";
    try {
      const a = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy" }));
      await act(async () => { await a.result.current.startSession("/proj/docs"); });
      expect(invokes.find((i) => i.cmd === "cli_session_using_folder")!.args.path).toBe("/proj/docs");
      expect(invokes.some((i) => i.cmd === "start_pty")).toBe(false);
      expect(a.result.current.status).toBe("error");
      expect(a.result.current.statusMessage).toContain("/proj");
    } finally {
      cli.folder = null;
    }
  });

  it("routes output, prompts and status by session", async () => {
    const outA = vi.fn(), outB = vi.fn();
    const a = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy", onRawOutput: outA }));
    const b = renderHook(() => useChatSession({ sessionId: "tab-b", command: "agy", onRawOutput: outB }));
    await act(async () => {});

    await emit("session-output", { session_id: "tab-a", data: [65] });
    expect(outA).toHaveBeenCalledTimes(1);
    expect(outB).not.toHaveBeenCalled();

    await emit("session-prompt", { session_id: "tab-b", prompt: { prompt_type: "confirm", message: "Allow?", options: ["Yes", "No"] } });
    expect(b.result.current.activePrompt?.message).toBe("Allow?");
    expect(a.result.current.activePrompt).toBeNull();

    // legacy single-session events are ignored now
    await emit("pty-output", { data: [66] });
    expect(outA).toHaveBeenCalledTimes(1);
  });

  it("dismissPrompt closes the panel without writing to the terminal, and a redraw doesn't reopen it", async () => {
    const h = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy" }));
    await act(async () => {});
    const prompt = { prompt_type: "confirm", message: "Allow?", options: ["Yes", "No"] };
    await emit("session-prompt", { session_id: "tab-a", prompt });
    expect(h.result.current.activePrompt?.message).toBe("Allow?");

    invokes.length = 0;
    act(() => h.result.current.dismissPrompt());
    expect(h.result.current.activePrompt).toBeNull();
    expect(invokes.filter((i) => i.cmd === "write_to_pty")).toEqual([]);

    // The CLI redrawing the same prompt right away stays hidden...
    await emit("session-prompt", { session_id: "tab-a", prompt });
    expect(h.result.current.activePrompt).toBeNull();
    // ...but a different prompt still shows.
    await emit("session-prompt", { session_id: "tab-a", prompt: { ...prompt, message: "Other?" } });
    expect(h.result.current.activePrompt?.message).toBe("Other?");
  });

  it("start / send / stop carry the hook's own session id", async () => {
    const a = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy" }));
    await act(async () => { await a.result.current.startSession("/proj"); });
    expect(a.result.current.status).toBe("running");
    await act(async () => { await a.result.current.sendMessage("hello"); });
    await act(async () => { await a.result.current.stopSession(); });
    const pty = invokes.filter((i) => ["start_pty", "write_to_pty", "stop_pty"].includes(i.cmd));
    expect(pty.map((i) => i.cmd)).toEqual(["start_pty", "write_to_pty", "stop_pty"]);
    for (const i of pty) expect(i.args.sessionId).toBe("tab-a");
  });

  it("a session ending in another tab doesn't stop this one", async () => {
    const a = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy" }));
    await act(async () => { await a.result.current.startSession("/proj"); });
    await emit("session-status", { session_id: "tab-b", status: "terminated" });
    expect(a.result.current.status).toBe("running");
    await emit("session-status", { session_id: "tab-a", status: "terminated" });
    expect(a.result.current.status).toBe("idle");
  });

  it("defaults to the main session", async () => {
    const m = renderHook(() => useChatSession({ command: "agy" }));
    await act(async () => { await m.result.current.startSession("/proj"); });
    expect(invokes.find((i) => i.cmd === "start_pty")!.args.sessionId).toBe("main");
    expect(m.result.current.sessionId).toBe("main");
  });

  it("streams raw binary chunks through the start_pty output Channel", async () => {
    const out = vi.fn();
    const a = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy", onRawOutput: out }));
    await act(async () => { await a.result.current.startSession("/proj"); });

    const startCall = invokes.find((i) => i.cmd === "start_pty");
    expect(startCall?.args.onOutput).toBeDefined();

    const buf = new Uint8Array([72, 105]).buffer;
    await act(async () => { startCall!.args.onOutput.onmessage(buf); });
    expect(out).toHaveBeenCalledTimes(1);
    expect(Array.from(out.mock.calls[0][0] as Uint8Array)).toEqual([72, 105]);
  });

  it("drops trailing chunks from a superseded or unmounted session's Channel", async () => {
    const out = vi.fn();
    const a = renderHook(() => useChatSession({ sessionId: "tab-a", command: "agy", onRawOutput: out }));
    await act(async () => { await a.result.current.startSession("/proj"); });
    const firstChannel = invokes.filter((i) => i.cmd === "start_pty")[0].args.onOutput;

    await act(async () => { await a.result.current.startSession("/proj2"); });
    const secondChannel = invokes.filter((i) => i.cmd === "start_pty")[1].args.onOutput;

    // Late chunk on the superseded channel must be ignored; new channel works.
    await act(async () => { firstChannel.onmessage(new Uint8Array([1, 2]).buffer); });
    expect(out).not.toHaveBeenCalled();

    await act(async () => { secondChannel.onmessage(new Uint8Array([3, 4]).buffer); });
    expect(out).toHaveBeenCalledTimes(1);
    expect(Array.from(out.mock.calls[0][0] as Uint8Array)).toEqual([3, 4]);

    // After unmount, late chunks on the active channel are also dropped.
    a.unmount();
    secondChannel.onmessage(new Uint8Array([5, 6]).buffer);
    expect(out).toHaveBeenCalledTimes(1);
  });
});

describe("pre-launch once across tabs", () => {
  it("two tabs starting together run preflight once; a later start skips it", async () => {
    const { preflightOnce } = await import("../lib/preflightOnce");
    preflightOnce.reset();
    const opts = (id: string) => ({ sessionId: id, command: "agy", preLaunchCommand: "bash", preLaunchArgs: ["agent-deck.sh"] });
    const a = renderHook(() => useChatSession(opts("tab-a")));
    const b = renderHook(() => useChatSession(opts("tab-b")));
    await act(async () => {});
    let pa!: Promise<void>, pb!: Promise<void>;
    await act(async () => {
      pa = a.result.current.startSession("/p/a");
      pb = b.result.current.startSession("/p/b");
      await new Promise((r) => setTimeout(r, 0));
    });
    // preflight reports success
    await emit("pre-launch-status", { success: true });
    await act(async () => { await pa; await pb; });
    expect(invokes.filter((i) => i.cmd === "start_pre_launch_command")).toHaveLength(1);
    expect(invokes.filter((i) => i.cmd === "start_pty").map((i) => i.args.sessionId).sort()).toEqual(["tab-a", "tab-b"]);
    expect(a.result.current.status).toBe("running");
    expect(b.result.current.status).toBe("running");

    const c = renderHook(() => useChatSession(opts("tab-c")));
    await act(async () => { await c.result.current.startSession("/p/c"); });
    expect(invokes.filter((i) => i.cmd === "start_pre_launch_command")).toHaveLength(1);
    expect(c.result.current.status).toBe("running");
  });
});
