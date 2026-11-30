// @ts-check
import { useCallback, useEffect, useRef, useState } from "react";

/**
 * A button's action (save, remove, send): whether it's running and what went wrong, instead of a
 * busy/error useState pair for each one.
 *
 *   const save = useAction((note) => addNote(patientId, note));
 *   <Button disabled={save.busy} onClick={async () => { if ((await save.run(text)).ok) setText(""); }}>
 *   {save.error && <p role="alert">{save.error.message}</p>}
 *
 * run(...args) never throws: it resolves to { ok: true, value } or { ok: false, error }, so a click
 * handler can't leave an unhandled rejection. A second run while one is busy is ignored ({ ok: false }).
 * reset() clears the error (e.g. when the form changes).
 *
 * @template {unknown[]} A
 * @template T
 * @param {(...args: A) => Promise<T>} action
 */
export function useAction(action) {
  const [state, setState] = useState({ busy: false, error: /** @type {any} */ (null) });
  const latest = useRef(action);
  const running = useRef(false);
  const mounted = useRef(true);
  useEffect(() => {
    latest.current = action;
  });
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const run = useCallback(
    /** @param {A} args @returns {Promise<{ ok: true, value: T } | { ok: false, error?: any }>} */
    async (...args) => {
      if (running.current) return { ok: false };
      running.current = true;
      setState({ busy: true, error: null });
      try {
        const value = await latest.current(...args);
        if (mounted.current) setState({ busy: false, error: null });
        return { ok: true, value };
      } catch (error) {
        if (mounted.current) setState({ busy: false, error });
        return { ok: false, error };
      } finally {
        running.current = false;
      }
    },
    [],
  );
  const reset = useCallback(() => setState((s) => (s.error ? { ...s, error: null } : s)), []);
  return { ...state, run, reset };
}
