const { app, BrowserWindow, globalShortcut, ipcMain, screen } = require('electron');
const path = require('path');

let mainWindow = null;
let dragInterval = null;

function createOverlayWindow() {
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

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    mainWindow.loadURL(devUrl);
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  }
}

function toggleOverlay(action = 'toggle') {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (mainWindow.isMinimized()) {
    mainWindow.restore();
    mainWindow.focus();
    mainWindow.webContents.send('carvy:activate');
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

ipcMain.on('carvy:drag-start', () => {
  if (!mainWindow || mainWindow.isDestroyed()) return;
  if (dragInterval) clearInterval(dragInterval);

  const startCursor = screen.getCursorScreenPoint();
  const startBounds = mainWindow.getBounds();

  dragInterval = setInterval(() => {
    if (!mainWindow || mainWindow.isDestroyed()) {
      clearInterval(dragInterval);
      dragInterval = null;
      return;
    }
    const cur = screen.getCursorScreenPoint();
    const nx = Math.round(startBounds.x + (cur.x - startCursor.x));
    const ny = Math.round(startBounds.y + (cur.y - startCursor.y));
    mainWindow.setPosition(nx, ny);
  }, 16);
});

ipcMain.on('carvy:drag-end', () => {
  if (dragInterval) {
    clearInterval(dragInterval);
    dragInterval = null;
  }
});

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

app.whenReady().then(() => {
  createOverlayWindow();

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
      console.log(`[Hotkey] Registered ${key} (${action})`);
    } else {
      console.warn(`[Hotkey] ${key} could not be registered (already in use by another app).`);
    }
  });
});

app.on('will-quit', () => {
  if (dragInterval) clearInterval(dragInterval);
  globalShortcut.unregisterAll();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
