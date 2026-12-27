import { ChevronDown } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

/** An adjacent, nonmodal instrument panel. Opening one never replaces the stage. */
export function Disclosure({ label, children, className }: {
  label: ReactNode;
  children: ReactNode;
  className: string;
}) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const root = useRef<HTMLDivElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      toggle.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open]);

  return (
    <div className={"lab-disclosure " + className} data-open={open} ref={root}
      onBlur={event => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}>
      <button ref={toggle} className="lab-trigger" type="button" aria-expanded={open}
        aria-controls={id} onClick={() => setOpen(!open)}>
        {label}<ChevronDown size={14} aria-hidden />
      </button>
      <div id={id} className="lab-flyout" hidden={!open}>{children}</div>
    </div>
  );
}
