// Minimal bridge. No secrets and no Node APIs are exposed to the renderer.
'use strict'

const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('aceDesktop', Object.freeze({
  isDesktop: true,
  platform: process.platform,
  /** Opens a native folder picker; resolves to the chosen path or null. */
  pickFolder: () => ipcRenderer.invoke('ace:pick-folder'),
  emergencyStopHotkey: 'Ctrl+Alt+Esc',
}))
