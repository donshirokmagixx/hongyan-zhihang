import path from 'node:path'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { createMissionAuditPlugin } from './bff/viteMissionAuditPlugin'
import { createCameraStreamPlugin } from './bff/viteCameraStreamPlugin'
import { createDemoExecutionPlugin } from './bff/viteDemoExecutionPlugin'
import { createPhaseThreeApiPlugin } from './bff/vitePhaseThreeApiPlugin'
import { createRlExecutionPlugin } from './bff/viteRlExecutionPlugin'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, __dirname, '')

  return {
    plugins: [
      react(),
      createMissionAuditPlugin(__dirname),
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
      fs: {
        allow: [path.resolve(__dirname, '..')],
      },
    },
  }
})
