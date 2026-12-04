/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        bg: {
          main: '#FFFFFF',
          secondary: '#F7F8FA',
        },
        text: {
          primary: '#202B3C',
          secondary: '#667085',
        },
        accent: {
          primary: '#315E91',
          success: '#32856A',
        },
        border: {
          subtle: '#E5E7EB',
        },
      },
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'Arial', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
