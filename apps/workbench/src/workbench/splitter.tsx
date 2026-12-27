import { useRef } from "react";

interface Props {
  name: string;
  value: number;
  onResize(value: number): void;
  reverse?: boolean;
  horizontal?: boolean;
  /** The pane owns its range, independently of the divider's orientation. */
  bounds?: readonly [number, number];
  initial: number;
}

/** Percentage of the containing grid, measured from the pane's outside edge. */
export function Splitter({ name, value, onResize, reverse, horizontal, bounds = [15, 34], initial }: Props) {
  const drag = useRef<{ origin: number; size: number; start: number } | null>(null);
  const sign = reverse ? -1 : 1;
  const [min, max] = bounds;
  const resize = (next: number) => onResize(Math.min(max, Math.max(min, Math.round(next))));
  return (
    <div
      role="separator"
      tabIndex={0}
      className="wb-splitter"
      aria-label={name}
      aria-orientation={horizontal ? "horizontal" : "vertical"}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-valuetext={value + "%"}
      title={name + " · Drag or use arrow keys · Double-click to reset"}
      onDoubleClick={() => resize(initial)}
      onKeyDown={(event) => {
        const { key } = event;
        if (key === "Home") resize(min);
        else if (key === "End") resize(max);
        else if (key === (horizontal ? "ArrowDown" : "ArrowRight")) resize(value + sign * 2);
        else if (key === (horizontal ? "ArrowUp" : "ArrowLeft")) resize(value - sign * 2);
        else return;
        event.preventDefault();
      }}
      onPointerDown={(event) => {
        const parent = event.currentTarget.parentElement;
        if (!parent || event.button !== 0) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = {
          origin: horizontal ? event.clientY : event.clientX,
          size: horizontal ? parent.clientHeight : parent.clientWidth,
          start: value,
        };
      }}
      onLostPointerCapture={() => { drag.current = null; }}
      onPointerMove={(event) => {
        const d = drag.current;
        if (!d || !d.size || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
        resize(d.start + sign * 100 * ((horizontal ? event.clientY : event.clientX) - d.origin) / d.size);
      }}
    />
  );
}
