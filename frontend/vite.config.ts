import tailwindcss from '@tailwindcss/vite';
import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const backendProxy = env.BACKEND_PROXY || 'http://localhost:8000';

  return {
    plugins: [tailwindcss(), sveltekit()],
    server: {
      // Loopback by default so the dev server is not reachable from the LAN; put a
      // reverse proxy in front for remote access (see deploy/README.md), or set
      // VITE_HOST=0.0.0.0 to expose it deliberately.
      host: process.env.VITE_HOST ?? '127.0.0.1',
      port: 5173,
      allowedHosts: true as any,
      proxy: {
        '/api': {
          target: backendProxy,
          changeOrigin: true,
          ws: true,
        },
      },
    },
    preview: {
      host: process.env.VITE_HOST ?? '127.0.0.1',
      port: 4173,
      allowedHosts: true as any,
    },
  };
});
