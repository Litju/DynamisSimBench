/** Descriptive statistics over inclusive sample indices. Never resample or bridge gaps. */
export function measure(t: Float64Array, y: Float64Array, start: number, end: number) {
  if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end >= t.length ||
      end <= start || t.length !== y.length) return null;
  let min = start, max = start, integral = 0, mean = 0, squares = 0;
  for (let i = start; i <= end; i++) {
    const value = y[i]!;
    if (!Number.isFinite(value) || !Number.isFinite(t[i])) return null;
    if (value < y[min]!) min = i;
    if (value > y[max]!) max = i;
    mean += (value - mean) / (i - start + 1);
    squares += value * value;
    if (i > start) {
      const dt = t[i]! - t[i - 1]!;
      if (!(dt > 0)) return null;
      integral += (value + y[i - 1]!) * 0.5 * dt;
    }
  }
  if (![mean, squares, integral].every(Number.isFinite)) return null;
  const count = end - start + 1;
  return { count, start, end, start_s: t[start]!, end_s: t[end]!, mean,
    rms: Math.sqrt(squares / count), integral, min: y[min]!, max: y[max]!,
    minFrame: min, maxFrame: max };
}

export function residual(t: Float64Array, a: Float64Array, other: Float64Array, b: Float64Array) {
  if (t.length !== other.length || a.length !== t.length || b.length !== t.length ||
      !t.every((time, i) => Number.isFinite(time) && time === other[i])) return null;
  const delta = a.map((value, i) => value - b[i]!);
  return delta.every(Number.isFinite) ? delta : null;
}
