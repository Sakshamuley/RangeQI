/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        ground: '#F6F7F4',
        surface: '#FFFFFF',
        ink: '#10201A',
        muted: '#3F5148',
        line: '#DDE3DC',
        accent: {
          DEFAULT: '#0E7A5F',
          tint: '#E6F3EE',
          deep: '#0B5F4A',
        },
        caution: {
          DEFAULT: '#E8A33D',
          tint: '#FBEBCB',
          text: '#7A4E05',
        },
        danger: {
          DEFAULT: '#B42318',
          tint: '#FEECEB',
          text: '#8A1C13',
        },
        // Back-compat alias so unmigrated pages stay readable while you update them
        rangeiq: {
          50: '#E6F3EE',
          100: '#CBE8DC',
          500: '#0E7A5F',
          600: '#0E7A5F',
          700: '#0B5F4A',
          900: '#10201A',
        },
      },
      fontFamily: {
        display: ['"Space Grotesk Variable"', '"Space Grotesk"', 'system-ui', 'sans-serif'],
        sans: ['"Inter Variable"', 'Inter', 'system-ui', '-apple-system', 'sans-serif'],
      },
      borderRadius: {
        card: '16px',
        control: '12px',
        chip: '10px',
        modal: '20px',
      },
    },
  },
  plugins: [],
}
