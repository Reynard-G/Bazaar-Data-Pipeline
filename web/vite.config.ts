import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

// One self-contained file, so a build can be reviewed by opening dist/index.html.
export default defineConfig(({ mode }) => ({ plugins: [vue(), viteSingleFile()], build: { outDir: mode === "preview" ? "dist-preview" : "dist" } }));
