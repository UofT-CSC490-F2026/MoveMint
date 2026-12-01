// hooks/useLoad.js and hooks/useAction.js.
import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useAction } from "@/hooks/useAction.js";
import { useLoad } from "@/hooks/useLoad.js";

/** A promise the test resolves or rejects when it wants. */
function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}

describe("useLoad", () => {
  it("loads, then is ready with the data", async () => {
    const { result } = renderHook(() => useLoad(async () => ({ name: "Margaret" }), []));
    expect(result.current.status).toBe("loading");
    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(result.current.data).toEqual({ name: "Margaret" });
  });

  it("never shows the earlier patient when the answers arrive out of order", async () => {
    const answers = { a: deferred(), b: deferred() };
    const signals = {};
    const { result, rerender } = renderHook(
      ({ id }) =>
        useLoad(
          (signal) => {
            signals[id] = signal;
            return answers[id].promise;
          },
          [id],
        ),
      { initialProps: { id: "a" } },
    );

    rerender({ id: "b" }); // switched patients before a's answer came back
    expect(signals.a.aborted).toBe(true);
    await act(async () => answers.b.resolve({ patient: "b" }));
    await act(async () => answers.a.resolve({ patient: "a" })); // late, and ignored
    expect(result.current.data).toEqual({ patient: "b" });
  });

  it("reports the error, and reload tries again", async () => {
    const load = vi
      .fn()
      .mockRejectedValueOnce(Object.assign(new Error("gone"), { status: 404 }))
      .mockResolvedValue([1]);
    const { result } = renderHook(() => useLoad(load, []));
    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.error.status).toBe(404);
    act(() => result.current.reload());
    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(result.current.data).toEqual([1]);
  });

  it("refresh keeps what's shown, and keeps it if the refresh fails", async () => {
    const next = deferred();
    const load = vi.fn().mockResolvedValueOnce(["first"]).mockReturnValueOnce(next.promise);
    const { result } = renderHook(() => useLoad(load, []));
    await waitFor(() => expect(result.current.status).toBe("ready"));
    act(() => result.current.refresh());
    expect(result.current).toMatchObject({ status: "ready", data: ["first"], refreshing: true });
    await act(async () => next.reject(new Error("offline")));
    expect(result.current).toMatchObject({ status: "ready", data: ["first"], refreshing: false });
    expect(result.current.refreshError.message).toBe("offline");
  });

  it("setData updates what's shown", async () => {
    const { result } = renderHook(() => useLoad(async () => ["a"], []));
    await waitFor(() => expect(result.current.status).toBe("ready"));
    act(() => result.current.setData((list) => [...list, "b"]));
    expect(result.current.data).toEqual(["a", "b"]);
  });
});

describe("useAction", () => {
  it("is busy while it runs, and resolves to ok with the value", async () => {
    const work = deferred();
    const { result } = renderHook(() => useAction(() => work.promise));
    let outcome;
    act(() => {
      outcome = result.current.run();
    });
    expect(result.current.busy).toBe(true);
    await act(async () => work.resolve("saved"));
    expect(await outcome).toEqual({ ok: true, value: "saved" });
    expect(result.current).toMatchObject({ busy: false, error: null });
  });

  it("keeps the error instead of throwing, and reset clears it", async () => {
    const { result } = renderHook(() =>
      useAction(async () => {
        throw new Error("That didn't work");
      }),
    );
    let outcome;
    await act(async () => {
      outcome = await result.current.run();
    });
    expect(outcome.ok).toBe(false);
    expect(result.current.error.message).toBe("That didn't work");
    act(() => result.current.reset());
    expect(result.current.error).toBeNull();
  });

  it("ignores a second press while the first is still running", async () => {
    const work = deferred();
    const action = vi.fn(() => work.promise);
    const { result } = renderHook(() => useAction(action));
    act(() => {
      result.current.run();
    });
    let second;
    await act(async () => {
      second = await result.current.run();
    });
    expect(second).toEqual({ ok: false });
    expect(action).toHaveBeenCalledTimes(1);
    await act(async () => work.resolve());
  });
});
