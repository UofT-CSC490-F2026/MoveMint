// @ts-check
/** Server-negotiated incremental uploads; the complete recording stays local for saving. */
export function createCoachingTransport() {
  const contexts = new Map();
  return {
    payload(full) {
      const context = contexts.get(full.session_id);
      if (!context) return full;
      return {
        ...full,
        live_context_token: context.context_token,
        frames: full.frames.filter((frame) => frame.t_ms >= context.next_start_ms),
      };
    },
    acknowledge(full, event) {
      if (event.type !== "complete") return;
      const context = event.summary?.coaching_transport;
      if (context?.fast && typeof context.context_token === "string" && Number.isFinite(context.next_start_ms)) {
        contexts.delete(full.session_id);
        contexts.set(full.session_id, context);
        if (contexts.size > 16) contexts.delete(contexts.keys().next().value);
      }
    },
    reset(sessionId) {
      contexts.delete(sessionId);
    },
  };
}
