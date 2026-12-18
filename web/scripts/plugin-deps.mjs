// The plugins' web parts' own JavaScript dependencies (WEB-289..WEB-291): each plugins/<name>/web
// that has a package.json gets its packages installed beside it (its node_modules), exactly as its
// package-lock.json pins them (`npm ci`: the versions, tarballs and checksums the lock file gives;
// no install scripts run). The bundler then finds them from the plugin's own code, and bundles them
// into the pages; the core's package.json names none of them (WEB-290). Run after the core's own
// `npm ci` (its postinstall), so `npm ci && npm run build` builds the pages with them.
// A package.json without a lock file, or a package that cannot be installed as the lock pins it,
// stops the build (exit 1) naming the plugin and its packages (WEB-291).
import { spawnSync } from 'node:child_process';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

// The checkout's plugins/, or the folder given as the first argument (the tests').
const PLUGINS = process.argv[2] ?? fileURLToPath(new URL('../../plugins/', import.meta.url));

/** The packages a web part's package.json lists, by name. */
function listed(dir) {
  const manifest = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8'));
  return Object.keys({ ...manifest.dependencies, ...manifest.devDependencies, ...manifest.optionalDependencies });
}

/** The plugins (by name, in order) whose web part has a package.json: [name, its web directory]. */
function webParts(root) {
  if (!existsSync(root)) return [];
  return readdirSync(root, { withFileTypes: true })
    .filter(d => d.isDirectory() && existsSync(join(root, d.name, 'web', 'package.json')))
    .map(d => [d.name, join(root, d.name, 'web')])
    .sort(([a], [b]) => a.localeCompare(b));
}

/** Installs each web part's packages as its lock file pins them: the error (naming the plugin and
 *  its packages) of the first that could not be, else null. `run` runs npm in a directory. */
function install(parts, run) {
  for (const [name, dir] of parts) {
    let packages;
    try {
      packages = listed(dir);
    } catch (e) {
      return `plugin ${name}: its web part's package.json cannot be read: ${e.message}`;
    }
    if (!packages.length) continue;
    const which = packages.join(', ');
    if (!existsSync(join(dir, 'package-lock.json'))) {
      return `plugin ${name}: its web part's package.json lists ${which}, but it has no package-lock.json to pin them `
        + `(run \`npm install --package-lock-only\` in plugins/${name}/web)`;
    }
    console.log(`📦 plugin ${name}: ${which}, as its package-lock.json pins them`);
    if (!run(dir)) {
      return `plugin ${name}: its web part's packages (${which}) could not be installed as its package-lock.json `
        + 'pins them (not to be had, or not matching the checksum the lock file gives)';
    }
  }
  return null;
}

const npmCi = dir => spawnSync('npm', ['ci', '--no-audit', '--no-fund', '--ignore-scripts'], { cwd: dir, stdio: 'inherit' }).status === 0;

const error = install(webParts(PLUGINS), npmCi);
if (error) {
  console.error(`❌ ${error}`);
  process.exit(1);
}
