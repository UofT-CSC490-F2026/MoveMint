// @ts-check
import { useCallback, useEffect, useRef, useState } from "react";

/**
 * Loads a screen's data: `load(signal)` runs on mount and whenever `deps` change, like useEffect (lint
 * checks the deps at each call, see eslint.config.js). When deps change before the answer arrives (a quick
 * switch to another patient), the old request is cancelled through `signal` and its answer ignored, so a
 * screen never shows the wrong person's data.
 *
 *   const { status, data, error, reload, refresh, setData } = useLoad((signal) => getToday({ signal }), []);
 *
 * status: "loading" | "ready" | "error". error: what load threw (e.g. an ApiError with .status 404).
 * reload(): show loading and load again (the Try again button).
 * refresh(): load again quietly (a Refresh button, or after a change), keeping what's shown. While it runs,
 *   refreshing is true; if it fails, what's shown stays and refreshError says why (until the next load).
 * setData(value | (data) => value): update what's shown, e.g. with the answer to a save.
 *
 * @template T
 * @param {(signal: AbortSignal) => Promise<T>} load
 * @param {unknown[]} deps
 */
export function useLoad(load, deps) {
  const [state, setState] = useState(
    /** @type {{ status: "loading" | "ready" | "error", data: T | null, error: unknown, refreshing: boolean,
     *   refreshError: unknown }} */ ({
      status: "loading",
      data: null,
      error: null,
      refreshing: false,
      refreshError: null,
    }),
  );
  const [attempt, setAttempt] = useState(0);
  const quiet = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    const isQuiet = quiet.current;
    quiet.current = false;
    const loading = {
      status: /** @type {const} */ ("loading"),
      data: null,
      error: null,
      refreshing: false,
      refreshError: null,
    };
    if (isQuiet) setState((s) => (s.status === "ready" ? { ...s, refreshing: true, refreshError: null } : s));
    else setState((s) => (s.status === "loading" && s.data === null ? s : loading));
    load(controller.signal).then(
      (data) => {
        if (controller.signal.aborted) return;
        setState({ status: "ready", data, error: null, refreshing: false, refreshError: null });
      },
      (error) => {
        if (controller.signal.aborted) return;
        setState((s) =>
          isQuiet && s.status === "ready"
            ? { ...s, refreshing: false, refreshError: error }
            : { status: "error", data: null, error, refreshing: false, refreshError: null },
        );
      },
    );
    return () => controller.abort();
    // The caller's deps, checked where useLoad is called (additionalHooks in eslint.config.js).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt]);

  const reload = useCallback(() => setAttempt((n) => n + 1), []);
  const refresh = useCallback(() => {
    quiet.current = true;
    setAttempt((n) => n + 1);
  }, []);
  const setData = useCallback(
    /** @param {T | ((data: T | null) => T)} update */
    (update) =>
      setState((s) => ({
        ...s,
        data: typeof update === "function" ? /** @type {(data: T | null) => T} */ (update)(s.data) : update,
      })),
    [],
  );
  return { ...state, reload, refresh, setData };
}
