#!/usr/bin/env node
// Audit item 5: adopt pnpm catalogs.
// 1) Collects external dependency versions across all workspace packages.
// 2) Versions used by >=2 packages become catalog entries in pnpm-workspace.yaml.
// 3) Rewrites those deps in each package.json to "catalog:".
// Run `pnpm install` afterwards to refresh the lockfile.
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = dirname(fileURLToPath(import.meta.url)) + "/..";
const pkgDirs = ["apps", "packages"];

const pkgs = [];
for (const d of pkgDirs) {
  for (const f of readdirSafe(join(ROOT, d))) {
    const pj = join(ROOT, d, f, "package.json");
    try {
      const j = JSON.parse(readFileSync(pj, "utf8"));
      pkgs.push({ path: pj, json: j });
    } catch {
      /* skip */
    }
  }
}

function readdirSafe(dir) {
  try {
    return require("node:fs").readdirSync(dir);
  } catch {
    return [];
  }
}

// Count external versions per name across dependencies + devDependencies.
const seen = new Map(); // name -> Map(version -> count)
for (const { json } of pkgs) {
  const deps = { ...json.dependencies, ...json.devDependencies };
  for (const [name, ver] of Object.entries(deps)) {
    if (!ver || ver.startsWith("workspace:") || ver.startsWith("catalog:")) continue;
    if (!seen.has(name)) seen.set(name, new Map());
    const m = seen.get(name);
    m.set(ver, (m.get(ver) ?? 0) + 1);
  }
}

// Catalog = names with 2+ usages of the SAME version (single-version names only,
// to avoid ambiguity; conflicting versions stay literal).
const catalog = {};
for (const [name, versions] of seen) {
  if (versions.size === 1) {
    const [ver, count] = [...versions.entries()][0];
    if (count >= 2) catalog[name] = ver;
  }
}
if (Object.keys(catalog).length === 0) {
  console.log("no shared external versions found — nothing to do");
  process.exit(0);
}

// Rewrite package.jsons.
let converted = 0;
for (const { path, json } of pkgs) {
  let touched = false;
  for (const section of ["dependencies", "devDependencies"]) {
    const deps = json[section];
    if (!deps) continue;
    for (const [name, ver] of Object.entries(deps)) {
      if (catalog[name] === ver) {
        deps[name] = "catalog:";
        touched = true;
        converted++;
      }
    }
  }
  if (touched) writeFileSync(path, JSON.stringify(json, null, 2) + "\n");
}

// Update pnpm-workspace.yaml (append/replace catalog block).
const wsPath = join(ROOT, "pnpm-workspace.yaml");
let ws = readFileSync(wsPath, "utf8");
ws = ws.replace(/\ncatalog:\n(?: {2}.*\n)+/, "\n");
const block =
  "\ncatalog:\n" +
  Object.entries(catalog)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([n, v]) => `  '${n}': '${v}'`)
    .join("\n") +
  "\n";
writeFileSync(wsPath, ws.trimEnd() + "\n" + block);

console.log(`catalog entries: ${Object.keys(catalog).length}, dep refs converted: ${converted}`);
console.log(JSON.stringify(catalog, null, 2));
