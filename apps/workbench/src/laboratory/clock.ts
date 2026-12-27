import { useEffect } from "react";
import { useLaboratoryStore } from "./store";

/** Advance playback with the wall clock while playing; never synthesise a frame. */
export function usePlaybackClock() {
  const playing = useLaboratoryStore((state) => state.playing);
  useEffect(() => {
    if (!playing) {
      return;
    }
    let previous = performance.now();
    let handle = requestAnimationFrame(function step(now) {
      useLaboratoryStore.getState().tick((now - previous) / 1000);
      previous = now;
      if (useLaboratoryStore.getState().playing) {
        handle = requestAnimationFrame(step);
      }
    });
    return () => cancelAnimationFrame(handle);
  }, [playing]);
}
