import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { viteExternalsPlugin } from 'vite-plugin-externals';

/**
 * Libraries which are provided by InvenTree, as global objects, so must not be bundled.
 * Based on the template of the InvenTree plugin creator.
 */
const externalLibs: Record<string, string> = {
  react: 'React',
  'react-dom': 'ReactDOM',
  '@lingui/core': 'LinguiCore',
  '@lingui/react': 'LinguiReact',
  '@mantine/core': 'MantineCore',
  '@mantine/notifications': 'MantineNotifications'
};

export default defineConfig({
  plugins: [
    react({ jsxRuntime: 'classic' }),
    viteExternalsPlugin(externalLibs)
  ],
  esbuild: {
    jsx: 'preserve'
  },
  build: {
    target: 'esnext',
    cssCodeSplit: false,
    // InvenTree uses the manifest to find the hashed name of each file
    manifest: true,
    outDir: '../inventree_ai_inventory_assistant/static',
    rollupOptions: {
      preserveEntrySignatures: 'exports-only',
      input: ['./src/Dashboard.tsx', './src/Page.tsx', './src/Panel.tsx'],
      output: {
        entryFileNames: '[name]-[hash].js',
        chunkFileNames: '[name]-[hash].js'
      },
      external: Object.keys(externalLibs)
    }
  }
});
