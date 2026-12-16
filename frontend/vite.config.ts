import { defineConfig } from 'vite'
export default defineConfig({
  define: { 'process.env.NODE_ENV': '"production"' },
  build: {
    outDir: 'dist',
    lib: {
      entry: 'src/main.tsx',
      name: 'Quantumn',
      formats: ['iife'],
      fileName: () => 'app.js',
      cssFileName: 'app',
    },
  },
})
