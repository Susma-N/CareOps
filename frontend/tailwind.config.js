/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#f0f4ff",
          100: "#e0eaff",
          500: "#4f6ef7",
          600: "#3b5be8",
          700: "#2d49cc",
          900: "#1a2d7a",
        },
        surface: {
          base: "#0f1117",
          sidebar: "#161b27",
          card: "#1e2535",
          border: "#2a3348",
          muted: "#8892a4",
        },
      },
      fontFamily: {
        sans: ["DM Sans", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};
