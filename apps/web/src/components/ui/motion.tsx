"use client";

import {
  createContext,
  useContext,
  forwardRef,
  useLayoutEffect,
  useRef,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  AnimatePresence,
  MotionConfig,
  motion,
  useIsPresent,
  type HTMLMotionProps,
} from "motion/react";
import { gsap } from "gsap";
import { CustomEase } from "gsap/dist/CustomEase";
import { cn } from "@/lib/utils";

export const SPRING = {
  type: "spring",
  stiffness: 380,
  damping: 30,
  mass: 0.8,
} as const;
export const EASE = [0.22, 1, 0.36, 1] as const;
const enter = { duration: 0.28, ease: EASE };
const exit = { duration: 0.2, ease: EASE };
const media = "(prefers-reduced-motion: reduce)";
function subscribe(change: () => void) {
  const query = window.matchMedia(media);
  query.addEventListener("change", change);
  return () => query.removeEventListener("change", change);
}
const Calm = createContext(true);
export function useCalm() {
  return useContext(Calm);
}

export function MotionRoot({ children }: { children: ReactNode }) {
  const calm = useSyncExternalStore(
    subscribe,
    () => window.matchMedia(media).matches,
    () => true,
  );
  return (
    <Calm.Provider value={calm}>
      <MotionConfig
        reducedMotion="user"
        transition={calm ? { duration: 0 } : SPRING}
      >
        {children}
      </MotionConfig>
    </Calm.Provider>
  );
}

// A shared position marker moves between siblings. Its label stays at native scale.
export const Press = forwardRef<
  HTMLButtonElement,
  Omit<HTMLMotionProps<"button">, "children"> & {
    children?: ReactNode;
    indicator?: string;
    selected?: boolean;
    order?: number;
  }
>(function Press(
  { children, indicator, selected, order, className, disabled, ...props },
  ref,
) {
  const calm = useCalm();
  const still = calm || disabled;
  const present = useIsPresent();
  const stagger = !calm && order !== undefined && order < 10;
  return (
    <motion.button
      ref={ref}
      disabled={disabled}
      inert={!present}
      initial={stagger ? { opacity: 0, x: -6 } : false}
      animate={
        stagger
          ? { opacity: 1, x: 0, transition: { ...enter, delay: order * 0.016 } }
          : undefined
      }
      exit={
        stagger
          ? { opacity: 0, x: -5, transition: { ...exit, delay: order * 0.009 } }
          : undefined
      }
      className={cn("press", indicator && "segment", className)}
      whileHover={still ? undefined : { y: indicator ? 0 : -1 }}
      whileTap={still ? undefined : { scale: indicator ? 0.97 : 0.975, y: 0 }}
      transition={calm ? { duration: 0 } : SPRING}
      aria-pressed={indicator && props.role !== "tab" ? selected : undefined}
      data-selected={indicator && selected ? "true" : undefined}
      {...props}
    >
      {indicator && selected && (
        <motion.span
          aria-hidden
          className="selection-fill"
          layoutId={calm ? undefined : indicator}
          transition={SPRING}
        />
      )}
      {children}
    </motion.button>
  );
});

function Panel({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  const present = useIsPresent();
  const calm = useCalm();
  return (
    <motion.div
      inert={!present}
      className={className}
      initial={calm ? false : { opacity: 0, y: 7 }}
      animate={{ opacity: 1, y: 0, transition: calm ? { duration: 0 } : enter }}
      exit={{
        opacity: 0,
        y: calm ? 0 : -4,
        transition: calm ? { duration: 0 } : exit,
      }}
    >
      {children}
    </motion.div>
  );
}
export function Swap({
  id,
  children,
  className,
}: {
  id: string | number;
  children: ReactNode;
  className?: string;
}) {
  return (
    <AnimatePresence initial={false} mode="wait">
      <Panel key={id} className={className}>
        {children}
      </Panel>
    </AnimatePresence>
  );
}

// Scope the timeline to a single route. Never animate entire page ancestors of a fixed overlay.
export function Cascade({
  children,
  className,
  sequence,
}: {
  children: ReactNode;
  className?: string;
  sequence: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const calm = useCalm();
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || calm) return;
    gsap.registerPlugin(CustomEase);
    const scope = gsap.context(() => {
      const items = Array.from(
        el.querySelectorAll("[data-enter],.studio-card,[data-metric]"),
      )
        .filter(
          (n) =>
            !n.closest("dialog") &&
            !n.parentElement?.closest(".studio-card,[data-enter]"),
        )
        .slice(0, 8);
      if (!items.length) return;
      const ease = CustomEase.create("studioOut", EASE.join(","));
      gsap.fromTo(
        items,
        { opacity: 0, y: 12 },
        {
          opacity: 1,
          y: 0,
          duration: 0.3,
          stagger: { amount: 0.13 },
          ease,
          clearProps: "transform,opacity",
          overwrite: "auto",
        },
      );
    }, el);
    return () => scope.revert();
  }, [calm, sequence]);
  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  );
}

// Native dialogs provide focus confinement, escape handling and focus restoration, including nested signing.
export function Sheet({
  children,
  title,
  close,
  drawer = false,
  testId,
  className,
}: {
  children: ReactNode;
  title: string;
  close: () => void;
  drawer?: boolean;
  testId?: string;
  className: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const calm = useCalm();
  const present = useIsPresent();
  useLayoutEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <motion.dialog
      ref={ref}
      aria-label={title}
      aria-modal="true"
      data-testid={testId}
      className={cn("studio-overlay", drawer && "drawer")}
      onCancel={(e) => {
        // React bubbles cancel from the signing dialog through the parent drawer.
        if (e.target !== e.currentTarget) return;
        e.stopPropagation();
        e.preventDefault();
        if (present) close();
      }}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0, transition: calm ? { duration: 0 } : exit }}
      transition={calm ? { duration: 0 } : enter}
    >
      <motion.div
        className={cn("sheet", className)}
        inert={!present}
        initial={calm ? false : drawer ? { x: 52 } : { scale: 0.958, y: 10 }}
        animate={{ x: 0, y: 0, scale: 1 }}
        transition={
          calm
            ? { duration: 0 }
            : drawer
              ? { ...enter, duration: 0.36 }
              : SPRING
        }
        exit={
          calm
            ? {}
            : {
                ...(drawer ? { x: 36 } : { scale: 0.98, y: 6 }),
                transition: exit,
              }
        }
      >
        {children}
      </motion.div>
    </motion.dialog>
  );
}
