import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    fs: { allow: [fileURLToPath(new URL('.', import.meta.url)),
      fileURLToPath(new URL('../backend/evaluation/assets/fonts', import.meta.url))] },
    proxy: { '/api': process.env.IVIF_API_URL || 'http://127.0.0.1:5000' },
  },
})
