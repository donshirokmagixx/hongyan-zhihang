import path from 'node:path'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { createMissionAuditPlugin } from './bff/viteMissionAuditPlugin'
import { createVisualEvidencePlugin } from './bff/viteVisualEvidencePlugin'
import { createCameraStreamPlugin } from './bff/viteCameraStreamPlugin'
import { createDemoExecutionPlugin } from './bff/viteDemoExecutionPlugin'
import { createPhaseThreeApiPlugin } from './bff/vitePhaseThreeApiPlugin'
import { createRlExecutionPlugin } from './bff/viteRlExecutionPlugin'
import { createRuntimePlugin } from './bff/viteRuntimePlugin'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, __dirname, '')

  return {
    cacheDir: path.resolve(__dirname, 'node_modules/.vite', mode),
    plugins: [
      react(),
      createRuntimePlugin(__dirname, env),
      createMissionAuditPlugin(__dirname),
      createVisualEvidencePlugin(__dirname, env),
      createCameraStreamPlugin({
        rootDir: __dirname,
        env,
      }),
      createRlExecutionPlugin({
        rootDir: __dirname,
        env,
      }),
      createDemoExecutionPlugin({
        rootDir: __dirname,
        env,
      }),
      createPhaseThreeApiPlugin({
        rootDir: __dirname,
        env,
      }),
    ],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },
    server: {
      proxy: {
        '/api/fpv': { target: 'http://127.0.0.1:8790', changeOrigin: false },
      },
      fs: {
        allow: [path.resolve(__dirname, '..')],
      },
    },
    preview: {
      proxy: {
        '/api/fpv': { target: 'http://127.0.0.1:8790', changeOrigin: false },
      },
    },
  }
})
