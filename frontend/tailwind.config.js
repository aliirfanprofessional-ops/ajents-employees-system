/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        vault: {
          950: "#05070a",
          900: "#0a0e14",
          850: "#0f141c",
          800: "#141a24",
          700: "#1c2430",
          600: "#2a3444",
          border: "#232c3a",
        },
        signal: {
          coin: "#f2b632",
          coin2: "#c98a1a",
          mint: "#3ddc97",
          amber: "#f2a93c",
          red: "#f0554c",
          ice: "#7ec8e3",
        },
      },
      fontFamily: {
        display: ["'Space Grotesk'", "sans-serif"],
        body: ["'Inter'", "sans-serif"],
        mono: ["'JetBrains Mono'", "monospace"],
      },
    },
  },
  plugins: [],
}
