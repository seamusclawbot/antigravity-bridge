import { createHash } from "node:crypto";
import { defineConfig } from "vite";
import { viteSingleFile } from "vite-plugin-singlefile";

export default defineConfig({
  plugins: [viteSingleFile({ useRecommendedBuildConfig: false }), {
    name: "assistant-csp",
    enforce: "post",
    generateBundle: {
      order: "post",
      handler(_, bundle) {
        const asset = bundle["assistant.html"];
        if (asset?.type !== "asset" || typeof asset.source !== "string")
          throw Error("Missing assistant HTML");
        const html = asset.source.replace(/\r\n?/g, "\n");
        function hashes(tag: string) {
          const pattern = new RegExp(`<${tag}\\b[^>]*>(.*?)</${tag}>`, "gis");
          const values = Array.from(html.matchAll(pattern), match =>
            `'sha256-${createHash("sha256").update(match[1]).digest("base64")}'`);
          if (!values.length) throw Error(`Missing inline ${tag}`);
          return values.join(" ");
        }
        const policy = `default-src 'none'; script-src ${hashes("script")}; style-src ${hashes("style")}`;
        asset.source = html.replace("<head>", `<head><meta http-equiv="Content-Security-Policy" content="${policy}">`);
      }
    }
  }],
  build: {
    outDir: "../src/agy_bridge/resources",
    modulePreload: false,
    emptyOutDir: false,
    assetsInlineLimit: 100_000_000,
    cssCodeSplit: false,
    target: "es2022",
    rollupOptions: { input: "assistant.html", output: { inlineDynamicImports: true } }
  }
});
