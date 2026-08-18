import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "rgb(var(--color-canvas) / <alpha-value>)",
        surface: "rgb(var(--color-surface) / <alpha-value>)",
        ink: "rgb(var(--color-ink) / <alpha-value>)",
        mist: "rgb(var(--color-mist) / <alpha-value>)",
        line: "rgb(var(--color-line) / <alpha-value>)",
        accent: "rgb(var(--color-accent) / <alpha-value>)",
        accentSoft: "rgb(var(--color-accent-soft) / <alpha-value>)",
        warn: "rgb(var(--color-warn) / <alpha-value>)",
        danger: "rgb(var(--color-danger) / <alpha-value>)",
        chalk: "rgb(var(--color-chalk) / <alpha-value>)",
        flare: "rgb(var(--color-flare) / <alpha-value>)",
        clay: "rgb(var(--color-clay) / <alpha-value>)",
        field: "rgb(var(--color-field) / <alpha-value>)",
      },
      fontFamily: {
        display: ["var(--font-display)", "ui-sans-serif", "system-ui"],
        body: ["var(--font-body)", "ui-sans-serif", "system-ui"],
      },
      boxShadow: {
        soft: "var(--shadow-soft)",
      },
      keyframes: {
        rise: {
          "0%": { opacity: "0", transform: "translateY(10px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        pulseBar: {
          "0%, 100%": { transform: "scaleX(0.35)", opacity: "0.55" },
          "50%": { transform: "scaleX(1)", opacity: "1" },
        },
      },
      animation: {
        rise: "rise 0.55s ease-out both",
        "rise-delayed": "rise 0.7s ease-out 0.08s both",
        "pulse-bar": "pulseBar 1.4s ease-in-out infinite",
      },
      backgroundImage: {
        "field-fade": "var(--field-fade)",
      },
    },
  },
  plugins: [],
};

export default config;
