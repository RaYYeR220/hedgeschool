// Copies the wllama WebAssembly binary next to the site so the graduate page can load it same-origin.
import { copyFileSync, mkdirSync, existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const src = join(root, "node_modules", "@wllama", "wllama", "esm", "wasm", "wllama.wasm");
const dst = join(root, "public", "wllama", "wllama.wasm");
if (!existsSync(src)) {
  console.warn("wllama.wasm not found in node_modules; run npm install first");
  process.exit(0);
}
mkdirSync(dirname(dst), { recursive: true });
copyFileSync(src, dst);
