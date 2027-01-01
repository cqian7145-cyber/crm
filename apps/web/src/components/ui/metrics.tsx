"use client";

// Light-only adaptations of DavidHDev/react-bits CountUp (count mode) and SpotlightCard.
// Upstream 4c1952cc331503abf366deb89df63eaca81f74d3. See ReactBits.LICENSE.md for MIT + Commons Clause.
import { animate, useInView } from "motion/react";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { EASE, useCalm } from "./motion";

export function CountUp({ to }: { to: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const valueRef = useRef(0);
  const visible = useInView(ref, { once: true });
  const calm = useCalm();
  useLayoutEffect(() => {
    if (!visible) return;
    const from = valueRef.current;
    function render(value: number) {
      valueRef.current = value;
      if (ref.current) ref.current.textContent = String(Math.round(value));
    }
    if (calm || from === to) {
      render(to);
      return;
    }
    const controls = animate(from, to, {
      duration: 0.38,
      ease: EASE,
      onUpdate: render,
      onComplete: () => render(to),
    });
    return () => controls.stop();
  }, [calm, to, visible]);
  return (
    <span className="tabular-nums">
      <span className="sr-only">{to}</span>
      <span ref={ref} aria-hidden>
        {to}
      </span>
    </span>
  );
}

export function SpotlightCard({ children }: { children: ReactNode }) {
  const calm = useCalm();
  return (
    <section
      data-metric
      onPointerMove={(event) => {
        if (calm || event.pointerType !== "mouse") return;
        const el = event.currentTarget;
        const rect = el.getBoundingClientRect();
        el.style.setProperty("--spot-x", event.clientX - rect.left + "px");
        el.style.setProperty("--spot-y", event.clientY - rect.top + "px");
      }}
    >
      {children}
    </section>
  );
}
