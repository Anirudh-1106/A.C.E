// Minimal, read-only bridge. No secrets and no Node APIs are exposed to the renderer.
'use strict'

const { contextBridge } = require('electron')

contextBridge.exposeInMainWorld('aceDesktop', Object.freeze({
  isDesktop: true,
  platform: process.platform,
}))
