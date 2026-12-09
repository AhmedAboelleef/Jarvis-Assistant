/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        jarvis: {
          void: '#02050d',
          navy: '#040b18',
          deep: '#071327',
          cyan: '#22d3ee',
          electric: '#00e5ff',
          blue: '#38bdf8',
          cobalt: '#0284c7',
        },
      },
      fontFamily: {
        mono: ['"JetBrains Mono"', '"Fira Code"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      boxShadow: {
        'hud-cyan': '0 0 24px rgba(34, 211, 238, 0.16), inset 0 0 18px rgba(34, 211, 238, 0.05)',
        'hud-strong': '0 0 36px rgba(0, 229, 255, 0.28)',
        'hud-error': '0 0 28px rgba(244, 63, 94, 0.26)',
      },
    },
  },
  plugins: [],
};
