import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

const stripComponentNames = () => ({
  name: "strip-component-names",
  transform(code, id) {
    if (process.env.NODE_ENV !== "production") return null;
    if (!id.endsWith(".vue")) return null;
    return code.replace(/__name:\s*["'][^"']+["']/g, '__name:""');
  },
});

export default defineConfig({
  plugins: [vue(), tailwindcss(), stripComponentNames()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  server: {
    sourcemap: false,
  },
  build: {
    sourcemap: false,
    minify: "terser",
    terserOptions: {
      compress: {
        drop_console: true,
        drop_debugger: true,
      },
      mangle: {
        toplevel: true,
      },
      format: {
        comments: false,
      },
    },
    rollupOptions: {
      output: {
        entryFileNames: "assets/[hash].js",
        chunkFileNames: "assets/[hash].js",
        assetFileNames: "assets/[hash].[ext]",
      },
    },
  },
  css: {
    devSourcemap: false,
  },
});
