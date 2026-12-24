const http = require('http');
const path = require('path');
const { spawn } = require('child_process');

const DEV_URL = 'http://localhost:5173';
const CHECK_URLS = ['http://127.0.0.1:5173', 'http://[::1]:5173', DEV_URL];
const ROOT_DIR = path.resolve(__dirname, '..');

function probeUrl(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      res.resume();
      resolve(res.statusCode >= 200 && res.statusCode < 500);
    });
    req.on('error', () => resolve(false));
    req.setTimeout(800, () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function isViteRunning() {
  for (const url of CHECK_URLS) {
    if (await probeUrl(url)) return true;
  }
  return false;
}

async function waitForVite(timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await isViteRunning()) return true;
    await new Promise((r) => setTimeout(r, 250));
  }
  return false;
}

async function main() {
  let viteProc = null;
  const alreadyRunning = await isViteRunning();

  if (!alreadyRunning) {
    console.log('[electron:dev] Starting Vite dev server on http://localhost:5173 ...');
    viteProc = spawn(process.platform === 'win32' ? 'npm.cmd' : 'npm', ['run', 'dev'], {
      cwd: ROOT_DIR,
      stdio: 'inherit',
      shell: process.platform === 'win32',
    });

    const ready = await waitForVite(25000);
    if (!ready) {
      console.error('[electron:dev] Timed out waiting for Vite on http://localhost:5173');
      if (viteProc) viteProc.kill();
      process.exit(1);
    }
  } else {
    console.log('[electron:dev] Reusing running Vite dev server on http://localhost:5173');
  }

  const electronEnv = { ...process.env, VITE_DEV_SERVER_URL: DEV_URL };
  delete electronEnv.ELECTRON_RUN_AS_NODE;

  const electronBin = require('electron');
  const electronProc = spawn(electronBin, ['.'], {
    cwd: ROOT_DIR,
    stdio: 'inherit',
    env: electronEnv,
  });

  const cleanup = () => {
    if (viteProc && !viteProc.killed) {
      viteProc.kill();
    }
  };

  process.on('SIGINT', cleanup);
  process.on('SIGTERM', cleanup);

  electronProc.on('exit', (code) => {
    cleanup();
    process.exit(code ?? 0);
  });
}

main().catch((err) => {
  console.error('[electron:dev] Failed:', err);
  process.exit(1);
});
