import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Builds one minified ES module that Home Assistant loads as the panel web
// component. The output goes into the integration so HACS ships it with the
// Python code. (Library mode is not used: it skips whitespace minification.)
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  define: { "process.env.NODE_ENV": JSON.stringify(mode) },
  build: {
    outDir: "../custom_components/ambientika/frontend",
    emptyOutDir: true,
    target: "es2022",
    sourcemap: false,
    modulePreload: false,
    rollupOptions: {
      input: "src/main.tsx",
      output: {
        format: "es",
        entryFileNames: "ambientika-panel.js",
        inlineDynamicImports: true,
      },
    },
  },
}));
