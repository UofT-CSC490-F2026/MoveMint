import { describe, expect, it, vi } from "vitest";
import { checkFraming, measureBrightness } from "../src/lib/framing.js";

export function person() {
  const points = Array.from({ length: 33 }, () => ({ x: .5, y: .5, visibility: .9 }));
  points[0].y = .1;
  points[27].y = points[28].y = .9;
  return points;
}

describe("camera positioning before exercise", () => {
  it("requires exactly one person", () => {
    expect(checkFraming({ landmarks: [] }).code).toBe("none");
    expect(checkFraming({ landmarks: [person(), person()] }).code).toBe("many");
  });
  it("accepts a visible full body", () => {
    expect(checkFraming({ landmarks: [person()] }).ok).toBe(true);
  });
  it.each([[0, "head"], [11, "head"], [12, "head"], [23, "feet"], [24, "feet"], [27, "feet"], [28, "feet"]])(
    "requires visible joint %s", (joint, code) => {
      const p = person();
      p[joint].visibility = .49;
      expect(checkFraming({ landmarks: [p] }).code).toBe(code);
    },
  );
  it("rejects a missing joint and exact image boundary", () => {
    const p = person();
    p[0] = undefined;
    expect(checkFraming({ landmarks: [p] }).code).toBe("head");
    p[0] = { x: .02, y: .1 };
    expect(checkFraming({ landmarks: [p] }).code).toBe("head");
  });
  it("uses patient-relative directions and detects excessive distance", () => {
    const p = person();
    p[23].x = p[24].x = .29;
    expect(checkFraming({ landmarks: [p] }).code).toBe("left");
    p[23].x = p[24].x = .71;
    expect(checkFraming({ landmarks: [p] }).code).toBe("right");
    p[27].y = p[28].y = .49;
    expect(checkFraming({ landmarks: [p] }).code).toBe("far");
  });
  it("defaults absent visibility to visible", () => {
    const p = person().map(({ visibility, ...point }) => point);
    expect(checkFraming({ landmarks: [p] }).ok).toBe(true);
  });
  it("does not darken an unavailable video and measures weighted luminance", () => {
    expect(measureBrightness(null)).toBe(1);
    expect(measureBrightness({ readyState: 1 })).toBe(1);
    const context = { drawImage: vi.fn(), getImageData: vi.fn(() => ({ data: new Uint8ClampedArray([255, 0, 0, 255]) })) };
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context);
    const video = { readyState: 2 };
    expect(measureBrightness(video)).toBeCloseTo(.2126);
    expect(context.drawImage).toHaveBeenCalledWith(video, 0, 0, 16, 9);
    context.getImageData.mockReturnValue({ data: new Uint8ClampedArray([255, 255, 255, 255]) });
    expect(measureBrightness(video)).toBeCloseTo(1);
  });
});
