import { describe, expect, it } from "vitest";
import { createCoachingTransport } from "@/lib/session/coachingTransport.js";

describe("incremental coaching transport", () => {
  it("keeps full recordings local and sends only the new rep after acknowledgement", () => {
    const transport = createCoachingTransport();
    const full = {
      session_id: "one",
      calibration: { start_ms: 0, end_ms: 3000 },
      frames: [0, 3000, 4000, 5000, 6000].map((t_ms) => ({ t_ms })),
    };
    expect(transport.payload(full)).toBe(full);
    const summary = { coaching_transport: { fast: true, context_token: "token", next_start_ms: 5000 } };
    transport.acknowledge(full, { type: "snapshot", summary });
    expect(transport.payload(full)).toBe(full);
    transport.acknowledge(full, { type: "complete", summary });
    expect(transport.payload(full).frames.map((f) => f.t_ms)).toEqual([5000, 6000]);
    expect(transport.payload(full).live_context_token).toBe("token");
    expect(full.frames).toHaveLength(5);
    expect(transport.payload({ ...full, session_id: "two" }).frames).toHaveLength(5);
    transport.reset("one");
    expect(transport.payload(full)).toBe(full);
  });
});
