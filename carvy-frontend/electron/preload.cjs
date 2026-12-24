const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('carvyOverlay', {
  onActivate: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('carvy:activate', listener);
    return () => ipcRenderer.removeListener('carvy:activate', listener);
  },
  onToggleVoice: (callback) => {
    const listener = () => callback();
    ipcRenderer.on('carvy:toggle-voice', listener);
    return () => ipcRenderer.removeListener('carvy:toggle-voice', listener);
  },
  startDrag: () => ipcRenderer.send('carvy:drag-start'),
  endDrag: () => ipcRenderer.send('carvy:drag-end'),
  setMode: (compact) => ipcRenderer.send('carvy:set-mode', compact),
  getRegisteredHotkeys: () => ipcRenderer.sendSync('carvy:get-hotkeys'),
});
