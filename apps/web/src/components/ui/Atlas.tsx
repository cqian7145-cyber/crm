"use client";
import { useId } from "react";
import { motion } from "motion/react";
import { grid, land } from "./land";
import { EASE, SPRING, useCalm } from "./motion";

export function Atlas() {
  const id = useId().replace(/:/g, "");
  const url = (key: string) => "url(#" + id + key + ")";
  const calm = useCalm();
  return (
    <svg className="atlas" viewBox="0 0 500 370" fill="none" aria-hidden="true">
      <defs>
        <radialGradient id={id + "ocean"} cx="34%" cy="22%" r="83%">
          <stop stopColor="#fff" />
          <stop offset=".56" stopColor="#e7f6ff" />
          <stop offset=".91" stopColor="#c6e2ff" />
          <stop offset="1" stopColor="#effaff" />
        </radialGradient>
        <linearGradient id={id + "blue"} x2=".8" y2="1">
          <stop stopColor="#8cd3ff" />
          <stop offset=".55" stopColor="#3b82f6" />
          <stop offset="1" stopColor="#2563eb" />
        </linearGradient>
        <pattern
          id={id + "dots"}
          width="4.3"
          height="4.3"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="2" cy="2" r="1.48" fill="#4a9aff" />
        </pattern>
        <filter id={id + "shadow"} x="-70%" y="-70%" width="255%" height="255%">
          <feDropShadow
            dx="0"
            dy="10"
            stdDeviation="12"
            floodColor="#2563eb"
            floodOpacity=".18"
          />
        </filter>
      </defs>
      <g stroke="#93c5fd" strokeOpacity=".55">
        <circle cx="250" cy="186" r="170" strokeDasharray="3 6" />
        <ellipse
          cx="250"
          cy="186"
          rx="233"
          ry="84"
          transform="rotate(-24 250 186)"
        />
        <ellipse
          cx="250"
          cy="186"
          rx="212"
          ry="75"
          transform="rotate(27 250 186)"
        />
      </g>
      <circle
        cx="250"
        cy="186"
        r="141"
        fill={url("ocean")}
        stroke="#fff"
        strokeWidth="2"
        filter={url("shadow")}
      />
      <path d={grid} stroke="#73b3ff" strokeWidth=".75" opacity=".4" />
      <path d={land} fill={url("dots")} opacity=".86" />
      {[
        "M141 133 Q251 34 328 158 Q296 187 295 247",
        "M295 247 Q227 148 141 133",
        "M76 280 Q176 324 392 103",
      ].map((d, i) => (
        <motion.path
          key={d}
          d={d}
          stroke={i === 2 ? "#2563eb" : "#3b82f6"}
          strokeWidth={i === 2 ? 2 : 1.4}
          strokeLinecap="round"
          initial={calm ? false : { pathLength: 0 }}
          animate={{ pathLength: 1 }}
          transition={{ ease: EASE, duration: 0.36, delay: 0.04 * i }}
        />
      ))}
      {[
        [141, 133],
        [328, 158],
        [295, 247],
        [76, 280],
        [420, 257],
        [83, 80],
      ].map(([x, y], i) => (
        <g key={i}>
          <circle cx={x} cy={y} r="13" fill="#3b82f6" opacity=".14" />
          <circle
            cx={x}
            cy={y}
            r={i > 3 ? 4 : 6}
            stroke="white"
            strokeWidth="2.5"
            fill="#3b82f6"
          />
        </g>
      ))}
      <motion.g
        filter={url("shadow")}
        initial={calm ? false : { x: -25, y: 17, opacity: 0 }}
        animate={{ x: 0, y: 0, opacity: 1 }}
        transition={{ duration: 0.42, ease: EASE }}
        whileHover={calm ? undefined : { x: 6, y: -5, transition: SPRING }}
      >
        <path
          d="M333 87 446 47 399 150 380 107Z"
          fill={url("blue")}
          stroke="#fff"
          strokeWidth="2"
          strokeLinejoin="round"
        />
        <path d="m380 107 66-60-57 78-10 9Z" fill="#1d4ed8" />
        <path d="M380 107 446 47 389 125 379 134Z" fill="#fff" opacity=".3" />
        <path
          d="m378 104 68-57"
          stroke="white"
          strokeWidth="2.4"
          strokeLinecap="round"
        />
      </motion.g>
      <g transform="translate(44 185) rotate(-6)" filter={url("shadow")}>
        <rect
          width="112"
          height="56"
          rx="13"
          fill="white"
          fillOpacity=".94"
          stroke="#fff"
        />
        <circle cx="27" cy="28" r="16" fill="#dbeafe" />
        <circle cx="27" cy="23" r="5" fill="#60a5fa" />
        <path d="M18 37a9 7 0 0 1 18 0" fill="#3b82f6" />
        <path
          d="M53 21h36"
          stroke="#60a5fa"
          strokeWidth="5"
          strokeLinecap="round"
        />
        <path
          d="M53 34h45"
          stroke="#bfdbfe"
          strokeWidth="4"
          strokeLinecap="round"
        />
      </g>
      <g transform="translate(337 265) rotate(8)" filter={url("shadow")}>
        <rect width="76" height="59" rx="14" fill="#fff" stroke="#fff" />
        {[12, 23, 18, 34].map((h, i) => (
          <rect
            key={h}
            x={14 + i * 13}
            y={46 - h}
            width="8"
            height={h}
            rx="3"
            fill={i === 3 ? "#3b82f6" : "#93c5fd"}
          />
        ))}
      </g>
    </svg>
  );
}
