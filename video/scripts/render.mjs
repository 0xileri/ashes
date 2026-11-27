// Renders the AshesDemo composition to ../out/ashes-demo.mp4 (1920x1080, 30 fps, H.264).
// Extra arguments are passed to `remotion render` (e.g. --frames=0-90 for a quick test).
// If video/public/soundtrack.mp3 exists it is mixed in; otherwise the video renders silent.
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const out = resolve(root, "..", "out", "ashes-demo.mp4");
mkdirSync(dirname(out), { recursive: true });

const cli = join(root, "node_modules", "@remotion", "cli", "remotion-cli.js");
// bt709 gives standard limited-range yuv420p with colour tags, which X and most players expect
const args = [cli, "render", "src/index.ts", "AshesDemo", out, "--codec=h264", "--color-space=bt709", "--jpeg-quality=95"];

if (process.platform === "win32" && process.arch === "arm64") {
  // Remotion ships no Windows-on-ARM renderer: use its x64 binaries (they run under emulation)
  // and the system's Microsoft Edge as the headless browser.
  const bin = join(root, "node_modules", "@remotion", "compositor-win32-x64-msvc");
  if (!existsSync(join(bin, "remotion.exe"))) {
    console.error("Missing x64 renderer. Run once:  npm install --no-save --force @remotion/compositor-win32-x64-msvc@4.0.547");
    process.exit(1);
  }
  args.push(`--binaries-directory=${bin}`);
  const edge = [process.env.REMOTION_BROWSER,
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe"].find((p) => p && existsSync(p));
  if (edge) args.push(`--browser-executable=${edge}`, "--chrome-mode=chrome-for-testing");
}

// your own public/soundtrack.mp3 wins; otherwise the generated score (npm run score)
const track = ["soundtrack.mp3", "ashes-score.wav"].find((f) => existsSync(join(root, "public", f)));
if (track) {
  const propsFile = join(root, ".render-props.json");
  writeFileSync(propsFile, JSON.stringify({ audio: track, audioVolume: track === "ashes-score.wav" ? 1 : 0.8 }));
  args.push(`--props=${propsFile}`);
  console.log(`Soundtrack: public/${track}`);
} else {
  console.log("No soundtrack in public/: rendering silent.");
}

args.push(...process.argv.slice(2));
const r = spawnSync(process.execPath, args, { cwd: root, stdio: "inherit" });
if (r.status === 0) console.log(`\nWrote ${out}`);
process.exit(r.status ?? 1);
