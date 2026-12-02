/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, type Plugin } from 'vite';

const root = path.dirname(fileURLToPath(import.meta.url));

/** The dev server's HMR socket is allowed in index.html's CSP for `npm run dev` only; production builds drop it. */
export function stripDevCsp(): Plugin {
  return {
    name: 'workforge-strip-dev-csp',
    apply: 'build',
    transformIndexHtml: (html) => html.replace(/ ws:\/\/localhost:5173/g, ''),
  };
}

export default defineConfig({
  root,
  base: './', // loaded from file:// inside Electron
  plugins: [react(), tailwindcss(), stripDevCsp()],
  resolve: {
    alias: {
      '@': path.join(root, 'src'),
      '@shared': path.join(root, '..', 'shared'),
    },
  },
  build: {
    outDir: path.join(root, 'dist'),
    emptyOutDir: true,
    sourcemap: true,
  },
  server: { port: 5173, strictPort: true },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: [path.join(root, 'src', 'test', 'setup.ts')],
  },
});
