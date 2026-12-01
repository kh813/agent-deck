// @vitest-environment jsdom
// Regression test: under React 18 <StrictMode>, SessionRuntime's mount effect
// runs setup -> cleanup -> setup without a re-render. OutputScheduler must
// still be alive after StrictMode's remount so terminal output is never dropped.
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, render } from "@testing-library/react";
import { themes } from "../utils/themes";

const written: Uint8Array[] = [];
let capturedOnRawOutput: ((raw: Uint8Array) => void) | undefined;

vi.mock("@tauri-apps/api/core", () => ({
  invoke: vi.fn(async () => undefined),
}));

vi.mock("../lib/terminalRenderer", () => ({
  recordOutputChunk: vi.fn(),
}));

vi.mock("../hooks/useChatSession", () => ({
  useChatSession: (opts: { onRawOutput?: (raw: Uint8Array) => void }) => {
    capturedOnRawOutput = opts.onRawOutput;
    return {
      sessionId: "tab-1",
      cwd: "",
      status: "running" as const,
      isStarting: false,
      activePrompt: null,
      statusMessage: null,
      startSession: vi.fn(),
      stopSession: vi.fn(),
      sendMessage: vi.fn(),
      respondToPrompt: vi.fn(),
      changeCwd: vi.fn(),
      showStatusMessage: vi.fn(),
      noteTerminalInput: vi.fn(),
    };
  },
}));

vi.mock("./TerminalView", () => ({
  TerminalView: ({ terminalRef }: { terminalRef: React.MutableRefObject<{ write: (d: Uint8Array) => void; focus: () => void } | null> }) => {
    terminalRef.current = {
      write: (d: Uint8Array) => written.push(d),
      focus: () => {},
    };
    return null;
  },
}));

const { SessionRuntime } = await import("./SessionRuntime");

afterEach(() => {
  cleanup();
  written.length = 0;
  capturedOnRawOutput = undefined;
});

describe("SessionRuntime under React StrictMode", () => {
  it("keeps delivering terminal output after StrictMode cleanup and remount", async () => {
    render(
      <React.StrictMode>
        <SessionRuntime
          sessionId="tab-1"
          active={true}
          initialCwd=""
          command="agy"
          args={[]}
          theme={Object.values(themes)[0].terminal}
          onState={() => {}}
          register={() => {}}
          onResize={() => {}}
        />
      </React.StrictMode>
    );

    expect(capturedOnRawOutput).toBeDefined();
    await act(async () => {
      capturedOnRawOutput!(new Uint8Array([65, 66, 67]));
    });

    expect(written).toHaveLength(1);
    expect(Array.from(written[0])).toEqual([65, 66, 67]);
  });
});
