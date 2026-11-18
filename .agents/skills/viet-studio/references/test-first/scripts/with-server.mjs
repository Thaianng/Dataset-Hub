#!/usr/bin/env node
// Start one or more servers, wait until their ports accept connections, run a
// command, then stop the servers. Exits with the command's exit code.
//
//   node with-server.mjs --server "npm run dev" --port 5173 -- node check.mjs
//   node with-server.mjs --server "node api.js" --port 3000 \
//                        --server "npm run dev" --port 5173 --timeout 60 -- npx playwright test
//
// Node standard library only. Server output goes to a log file whose path is
// printed; its tail is shown if a server fails to come up.

import { spawn } from 'node:child_process';
import { connect } from 'node:net';
import { mkdtempSync, openSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const USAGE = 'usage: with-server.mjs --server "<cmd>" --port <n> [--server ... --port ...] [--timeout <seconds>] -- <command> [args]';

function parseArgs(argv) {
  const servers = [];
  const ports = [];
  let timeout = 30;
  let i = 0;
  for (; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--') { i++; break; }
    if (arg === '--help' || arg === '-h') { console.log(USAGE); process.exit(0); }
    if (arg === '--server') servers.push(argv[++i]);
    else if (arg === '--port') ports.push(Number(argv[++i]));
    else if (arg === '--timeout') timeout = Number(argv[++i]);
    else fail(`unknown argument: ${arg}`);
  }
  const command = argv.slice(i);
  if (servers.length === 0) fail('at least one --server is required');
  if (servers.length !== ports.length) fail('each --server needs a matching --port');
  if (ports.some((p) => !Number.isInteger(p) || p < 1 || p > 65535)) fail('ports must be integers from 1 to 65535');
  if (!Number.isFinite(timeout) || timeout <= 0) fail('--timeout must be a positive number of seconds');
  if (command.length === 0) fail('no command given after --');
  return { servers: servers.map((cmd, n) => ({ cmd, port: ports[n] })), timeout, command };
}

function fail(message) {
  console.error(`with-server: ${message}\n${USAGE}`);
  process.exit(2);
}

function portOpen(port) {
  return new Promise((resolve) => {
    const socket = connect({ port, host: '127.0.0.1' });
    const done = (open) => { socket.destroy(); resolve(open); };
    socket.setTimeout(1000, () => done(false));
    socket.once('connect', () => done(true));
    socket.once('error', () => done(false));
  });
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function waitForPort(port, seconds, child) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) return false; // the server died while starting
    if (await portOpen(port)) return true;
    await sleep(250);
  }
  return false;
}

function stop(child) {
  if (child.exitCode !== null || child.signalCode !== null) return Promise.resolve();
  return new Promise((resolve) => {
    const kill = (signal) => {
      // Negative pid signals the whole process group, so children of
      // "npm run dev" style wrappers are stopped too.
      try { process.kill(-child.pid, signal); } catch { try { child.kill(signal); } catch { /* already gone */ } }
    };
    const hard = setTimeout(() => kill('SIGKILL'), 5000);
    child.once('exit', () => { clearTimeout(hard); resolve(); });
    kill('SIGTERM');
  });
}

function tail(file, lines = 20) {
  try { return readFileSync(file, 'utf8').trimEnd().split('\n').slice(-lines).join('\n'); } catch { return ''; }
}

const { servers, timeout, command } = parseArgs(process.argv.slice(2));
const logDir = mkdtempSync(join(tmpdir(), 'with-server-'));
const started = [];
let exitCode = 1;

async function cleanup() {
  await Promise.all(started.map(stop));
}

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, async () => { await cleanup(); process.exit(130); });
}

try {
  for (const [n, server] of servers.entries()) {
    // A port that is already open means the command would run against some
    // other, possibly stale, server. Refuse instead of testing the wrong thing.
    if (await portOpen(server.port)) {
      throw new Error(`port ${server.port} is already in use; stop the process holding it first`);
    }
    const logFile = join(logDir, `server-${n + 1}.log`);
    const out = openSync(logFile, 'a');
    const child = spawn(server.cmd, { shell: true, detached: true, stdio: ['ignore', out, out] });
    started.push(child);
    console.error(`with-server: starting "${server.cmd}" (log: ${logFile})`);
    if (!(await waitForPort(server.port, timeout, child))) {
      const reason = child.exitCode !== null ? `exited with code ${child.exitCode}` : `not listening after ${timeout}s`;
      throw new Error(`server on port ${server.port} ${reason}\n--- last log lines ---\n${tail(logFile)}`);
    }
    console.error(`with-server: port ${server.port} is ready`);
  }

  exitCode = await new Promise((resolve, reject) => {
    const run = spawn(command[0], command.slice(1), { stdio: 'inherit' });
    run.once('error', reject);
    run.once('exit', (code, signal) => resolve(signal ? 1 : code ?? 1));
  });
} catch (error) {
  console.error(`with-server: ${error.message}`);
  exitCode = 1;
} finally {
  await cleanup();
}

process.exit(exitCode);
