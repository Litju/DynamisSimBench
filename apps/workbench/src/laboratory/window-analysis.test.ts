import { describe, it, expect } from "vitest";
import { measure, residual } from "./window-analysis";

const t = Float64Array.of(0, 0.5, 2, 3);
const y = Float64Array.of(-8, 2, 4, 0);

describe("sample window analysis", () => {
  it("keeps absolute peak indices and integrates using actual sample intervals", () => {
    expect(measure(t, y, 1, 3)).toEqual({
      min: 0, max: 4, minFrame: 3, maxFrame: 2, count: 3, start: 1, end: 3,
      start_s: 0.5, end_s: 3, mean: 2, rms: Math.sqrt(20 / 3), integral: 6.5,
    });
  });
  it("refuses missing samples, bad windows and nonmonotonic time", () => {
    expect(measure(t, y, 2, 2)).toBeNull();
    expect(measure(t, y, -1, 3)).toBeNull();
    expect(measure(t, y.map(() => NaN), 0, 3)).toBeNull();
    expect(measure(t.slice().reverse(), y, 0, 3)).toBeNull();
  });
  it("subtracts only on identical grids", () => {
    expect(residual(t, y, t, y)).toEqual(new Float64Array(4));
    expect(residual(t, y, t.map(x => x + 0.01), y)).toBeNull();
    expect(residual(t, y, t, y.slice(1))).toBeNull();
  });
});
