export const C = {
  bg: "#0e0e0d",
  panel: "#171615",
  panel2: "#1f1e1c",
  line: "#34312d",
  ash: "#ddd6ca",
  ashDim: "#8f887d",
  ember: "#ff7a1a",
  emberDim: "#7a3a0d",
  green: "#4cc38a",
  red: "#e5484d",
  blue: "#8cc8ef",
  purple: "#c9a6ff",
  stone: "#5b5852",
};

export const F = {
  mono: '"Cascadia Mono", "Cascadia Code", Consolas, "Courier New", monospace',
  sans: '"Segoe UI", system-ui, sans-serif',
  serif: 'Georgia, "Times New Roman", serif',
};

export const ROOM_NAMES: Record<string, string> = {
  hall: "Hall", bedroom: "Bedroom", kitchen: "Kitchen", library: "Library",
  basement: "Basement", laboratory: "Laboratory", exit: "Exit",
};

// public collapse schedule from scenarios/house_v1/manifest.json
export const SCHEDULE: Record<string, number> = {
  hall: 14, bedroom: 6, kitchen: 4, library: 11, basement: 8, laboratory: 13, exit: 14,
};

// the 15 world files per room, from scenarios/house_v1/manifest.json
export const ROOM_FILES: [string, string[]][] = [
  ["hall", ["notice.txt", "map.artifact"]],
  ["kitchen", ["recipe.txt", "oven.txt", "letter.artifact"]],
  ["bedroom", ["diary.txt", "photo.artifact"]],
  ["library", ["catalog.txt", "research.artifact"]],
  ["basement", ["brass_key.tag", "iron_key.tag"]],
  ["laboratory", ["panel.txt", "battery.tag", "software.artifact"]],
  ["exit", ["door.txt"]],
];
