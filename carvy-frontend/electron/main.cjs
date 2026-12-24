const { app, BrowserWindow, globalShortcut, ipcMain, screen } = require('electron');
const fs = require('fs');
const http = require('http');
const path = require('path');

const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.mjs': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff2': 'font/woff2',
};

let mainWindow = null;
let dragInterval = null;
let staticServer = null;
const registeredHotkeys = new Set();

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
}

function stopDrag() {
  if (dragInterval) {
    clearInterval(dragInterval);
    dragInterval = null;
  }
}

function startStaticServer(distDir) {
  const indexHtmlPath = path.join(distDir, 'index.html');
  if (!fs.existsSync(indexHtmlPath)) {
    return Promise.reject(
      new Error(`Built frontend not found at ${indexHtmlPath}. Run "npm run build" first.`)
    );
  }

  const handler = (req, res) => {
    const reqPath = (req.url || '/').split('?')[0];
    let relPath = reqPath === '/' ? 'index.html' : decodeURIComponent(reqPath).replace(/^\/+/, '');
    let filePath = path.resolve(distDir, relPath);

    if (!filePath.startsWith(distDir + path.sep) && filePath !== indexHtmlPath) {
      res.writeHead(403, { 'Content-Type': 'text/plain; charset=utf-8' });
      res.end('Forbidden');
      return;
    }

    if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
      filePath = indexHtmlPath;
    }

    const ext = path.extname(filePath).toLowerCase();
    const contentType = MIME_TYPES[ext] || 'application/octet-stream';
    fs.readFile(filePath, (err, data) => {
      if (err) {
        res.writeHead(500, { 'Content-Type': 'text/plain; charset=utf-8' });
        res.end('Internal server error');
        return;
      }
      res.writeHead(200, { 'Content-Type': contentType });
      res.end(data);
    });
  };

  const candidatePorts = [4173, 4174, 5173, 0];

  const tryListen = (idx) =>
    new Promise((resolve, reject) => {
      if (idx >= candidatePorts.length) {
        reject(new Error('Unable to bind local static server for Electron overlay.'));
        return;
      }
      const port = candidatePorts[idx];
      const server = http.createServer(handler);
      server.once('error', (err) => {
        server.close();
        if (err && (err.code === 'EADDRINUSE' || err.code === 'EACCES')) {
          tryListen(idx + 1).then(resolve, reject);
        } else {
          reject(err);
        }
      });
      server.listen(port, '127.0.0.1', () => {
        staticServer = server;
        const addr = server.address();
        resolve(`http://127.0.0.1:${addr.port}`);
      });
    });

  return tryListen(0);
}

function renderLoadErrorHtml(title, detail) {
  const esc = (s) =>
    String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  return `data:text/html;charset=utf-8,${encodeURIComponent(`<!doctype html>
<html>
<head><meta charset="utf-8"><title>Carvy Load Error</title></head>
<body style="margin:0;padding:16px;font-family:system-ui,sans-serif;background:#0b1224;color:#f1f5f9;border:1px solid rgba(248,113,113,.5);border-radius:14px;">
  <div style="font-weight:600;color:#fca5a5;margin-bottom:6px;">${esc(title)}</div>
  <div style="font-size:12px;color:#cbd5e1;white-space:pre-wrap;margin-bottom:10px;">${esc(detail)}</div>
  <button onclick="location.reload()" style="padding:6px 12px;border-radius:8px;border:none;background:#22d3ee;color:#050814;font-weight:600;cursor:pointer;">Retry</button>
</body>
</html>`)}`;
}

async function createOverlayWindow() {
  const { workArea } = screen.getPrimaryDisplay();
  const winWidth = 560;
  const winHeight = 295;
  const startX = workArea.x + workArea.width - winWidth - 24;
  const startY = workArea.y + Math.round((workArea.height - winHeight) / 2);

  mainWindow = new BrowserWindow({
    width: winWidth,
    height: winHeight,
    x: startX,
    y: startY,
    show: true,
    transparent: true,
    frame: false,
    alwaysOnTop: true,
    skipTaskbar: false,
    resizable: true,
    hasShadow: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.on('blur', stopDrag);
  mainWindow.on('hide', stopDrag);
  mainWindow.on('closed', () => {
    stopDrag();
    mainWindow = null;
  });

  let devRetries = 0;
  const devUrl = process.env.VITE_DEV_SERVER_URL;

  mainWindow.webContents.on('did-fail-load', (_event, errorCode, errorDescription, validatedURL) => {
    if (errorCode === -3) return; // ERR_ABORTED
    console.error(`[Electron] Failed to load ${validatedURL}: (${errorCode}) ${errorDescription}`);
    if (devUrl && devRetries < 3 && mainWindow && !mainWindow.isDestroyed()) {
      devRetries += 1;
      setTimeout(() => {
        if (mainWindow && !mainWindow.isDestroyed()) {
          mainWindow.loadURL(devUrl).catch(() => {});
        }
      }, 1000);
      return;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow
        .loadURL(
          renderLoadErrorHtml(
            'Carvy UI failed to load',
            `${errorDescription} (${errorCode})\nURL: ${validatedURL}`
          )
        )
        .catch(() => {});
    }
  });

  if (devUrl) {
    await mainWindow.loadURL(devUrl);
  } else {
    const distDir = path.resolve(__dirname, '..', 'dist');
    try {
      const localUrl = await startStaticServer(distDir);
      console.log(`[Electron] Serving dist/ at ${localUrl}`);
      await mainWindow.loadURL(localUrl);
    } catch (err) {
      console.error('[Electron] Static server error:', err);
      await mainWindow.loadURL(renderLoadErrorHtml('Carvy build missing', err.message || String(err)));
    }
  }
}

function toggleOverlay(action = 'toggle') {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
    mainWindow.focus();
    mainWindow.webContents.send('carvy:activate');
    if (action === 'voice') {
      mainWindow.webContents.send('carvy:toggle-voice');
    }
    return;
  }
  if (!mainWindow.isVisible() || !mainWindow.isFocused()) {
    mainWindow.show();
    mainWindow.focus();
    mainWindow.webContents.send('carvy:activate');
    if (action === 'voice') {
      mainWindow.webContents.send('carvy:toggle-voice');
    }
    return;
  }
  if (action === 'voice') {
    mainWindow.webContents.send('carvy:toggle-voice');
  } else {
    mainWindow.hide();
  }
}

ipcMain.on('carvy:get-hotkeys', (event) => {
  event.returnValue = Array.from(registeredHotkeys);
});

ipcMain.on('carvy:drag-start', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  stopDrag();

  const startCursor = screen.getCursorScreenPoint();
  const startBounds = mainWindow.getBounds();

  dragInterval = setInterval(() => {
    if (!mainWindow || mainWindow.isDestroyed()) {
      stopDrag();
      return;
    }
    const cur = screen.getCursorScreenPoint();
    const nx = Math.round(startBounds.x + (cur.x - startCursor.x));
    const ny = Math.round(startBounds.y + (cur.y - startCursor.y));
    mainWindow.setPosition(nx, ny);
  }, 16);
});

ipcMain.on('carvy:drag-end', stopDrag);

ipcMain.on('carvy:set-mode', (_event, compact) => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  const bounds = mainWindow.getBounds();
  const { workArea } = screen.getDisplayMatching(bounds);
  const targetW = Math.min(compact ? 560 : 900, workArea.width);
  const targetH = Math.min(compact ? 295 : 680, workArea.height);

  let nextX = bounds.x;
  let nextY = bounds.y;
  if (nextX + targetW > workArea.x + workArea.width) {
    nextX = workArea.x + workArea.width - targetW - 16;
  }
  if (nextY + targetH > workArea.y + workArea.height) {
    nextY = workArea.y + workArea.height - targetH - 16;
  }
  if (nextX < workArea.x) nextX = workArea.x;
  if (nextY < workArea.y) nextY = workArea.y;

  if (
    bounds.width !== targetW ||
    bounds.height !== targetH ||
    bounds.x !== Math.round(nextX) ||
    bounds.y !== Math.round(nextY)
  ) {
    mainWindow.setBounds({
      x: Math.round(nextX),
      y: Math.round(nextY),
      width: targetW,
      height: targetH,
    });
  }
});

if (gotSingleInstanceLock) {
  app.on('second-instance', () => {
    if (!mainWindow || mainWindow.isDestroyed()) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
    mainWindow.webContents.send('carvy:activate');
  });

  app.whenReady().then(async () => {
    await createOverlayWindow();

    const hotkeys = [
      { key: 'CommandOrControl+Space', action: 'toggle' },
      { key: 'CommandOrControl+Shift+Space', action: 'toggle' },
      { key: 'Alt+J', action: 'voice' },
    ];
    hotkeys.forEach(({ key, action }) => {
      const ok = globalShortcut.register(key, () => {
        toggleOverlay(action);
      });
      if (ok) {
        registeredHotkeys.add(key);
        console.log(`[Hotkey] Registered ${key} (${action})`);
      } else {
        console.warn(`[Hotkey] ${key} could not be registered (already in use by another app).`);
      }
    });
  });
}

app.on('will-quit', () => {
  stopDrag();
  globalShortcut.unregisterAll();
  if (staticServer) {
    try {
      staticServer.close();
    } catch {
      // ignore
    }
    staticServer = null;
  }
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
