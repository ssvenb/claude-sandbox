// How an agent's chat bridge (agents/<name>/chat.mjs) finds its agent: the SDK its install.sh put in
// the image, and the CLI that SDK starts. The wire a bridge speaks to the host (its events and its
// commands) is not here: it is the sandbox service's chat-wire.mjs.
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { spawnSync } from 'node:child_process';

// The agent's SDK, from where its install.sh put it (outside any project, so not on a resolve path).
export async function sdk(name) {
  const dir = process.env.AGENT_SDK_DIR || '/opt/agent-sdk';
  const found = createRequire(dir + '/').resolve(name);
  return import(pathToFileURL(found).href);
}

// The agent's CLI, for its SDK to start: $AGENT_LAUNCH_CMD, which may be a wrapper with arguments
// (an SDK wants one executable), else `given`, else `name` on the PATH. With none it throws, and
// the bridge tells the page.
export async function executable(name, given) {
  const cmd = (process.env.AGENT_LAUNCH_CMD || '').trim();
  if (!cmd) return given || onPath(name);
  if (!/\s/.test(cmd)) return cmd;
  const { mkdtempSync, writeFileSync } = await import('node:fs');
  const { tmpdir } = await import('node:os');
  const path = mkdtempSync(tmpdir() + '/agent-launch-') + '/agent';
  writeFileSync(path, `#!/bin/sh\nexec ${cmd} "$@"\n`, { mode: 0o700 });
  return path;
}

function onPath(name) {
  const found = spawnSync('sh', ['-c', 'command -v "$1"', 'sh', name], { encoding: 'utf8' }).stdout?.trim();
  if (found) return found;
  throw new Error(`There is no ${name} on the PATH: the agent cannot start.`);
}
