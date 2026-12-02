// A.C.E. desktop shell (Electron main process).
//
// Security model:
//  * The renderer is sandboxed and context-isolated, with no Node access.
//  * The backend token is injected here into requests bound for the backend
//    origin only, so renderer JavaScript never sees it.
//  * Only microphone access from the ACE origin is granted. Every other permission is denied.
//  * Navigation is locked to the ACE origin. https links open in the system browser.
'use strict'

const { app, BrowserWindow, Menu, dialog, globalShortcut, ipcMain, session, shell } = require('electron')
const fs = require('node:fs')
const path = require('node:path')
const { Backend, REPO_DIR } = require('./backend')

const DEV = process.env.ACE_DEV === '1'
const DIST_INDEX = path.join(REPO_DIR, 'frontend', 'dist', 'index.html')

// Dev-only end-to-end audio testing: feed a WAV file as the microphone.
// Ignored unless ACE_DEV=1, so it can never affect a normal launch.
if (DEV && process.env.ACE_FAKE_MIC_WAV) {
  app.commandLine.appendSwitch('use-fake-device-for-media-stream')
  app.commandLine.appendSwitch('use-file-for-fake-audio-capture', process.env.ACE_FAKE_MIC_WAV)
}

if (!app.requestSingleInstanceLock()) {
  app.quit()
  process.exit(0)
}

let mainWindow = null
let backend = null

function splashHtml(message, isError = false) {
  const color = isError ? '#f87171' : '#67e8f9'
  return (
    'data:text/html;charset=utf-8,' +
    encodeURIComponent(`<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<body style="margin:0;height:100vh;display:grid;place-items:center;background:#04070c;color:#d7e6f2;font:14px 'Segoe UI',sans-serif">
<div style="text-align:center;max-width:560px;padding:24px">
<div style="letter-spacing:.35em;font-size:22px;color:#67e8f9;font-weight:600">A.C.E</div>
<div style="margin-top:18px;color:${color};white-space:pre-wrap">${message.replace(/[<>&]/g, '')}</div>
</div></body>`)
  )
}

function hardenSession(origin, token) {
  const ses = session.defaultSession

  // Attach the bearer token to backend API calls only.
  ses.webRequest.onBeforeSendHeaders({ urls: [`${origin}/api/*`] }, (details, cb) => {
    details.requestHeaders.Authorization = `Bearer ${token}`
    cb({ requestHeaders: details.requestHeaders })
  })

  const isAce = (url) => {
    try {
      return new URL(url).origin === origin
    } catch {
      return false
    }
  }

  ses.setPermissionRequestHandler((wc, permission, cb, details) => {
    const audioOnly =
      permission === 'media' &&
      Array.isArray(details.mediaTypes) &&
      details.mediaTypes.length > 0 &&
      details.mediaTypes.every((t) => t === 'audio')
    cb(audioOnly && isAce(details.requestingUrl || wc.getURL()))
  })
  ses.setPermissionCheckHandler((_wc, permission, requestingOrigin, details) => {
    if (permission !== 'media' || !isAce(requestingOrigin)) return false
    // Microphone only. Camera stays denied until Vision Mode (Phase 4) adds explicit consent.
    return details?.mediaType === 'audio'
  })
}

function lockNavigation(win, origin) {
  win.webContents.on('will-navigate', (e, url) => {
    if (new URL(url).origin !== origin) e.preventDefault()
  })
  win.webContents.setWindowOpenHandler(({ url }) => {
    try {
      if (new URL(url).protocol === 'https:') void shell.openExternal(url)
    } catch {
      /* ignore malformed */
    }
    return { action: 'deny' }
  })
  win.webContents.on('will-attach-webview', (e) => e.preventDefault())
}

const STOP_HOTKEY = 'CommandOrControl+Alt+Escape'

/** Emergency stop that works even when ACE is not focused. */
function registerEmergencyStop(origin, token) {
  const ok = globalShortcut.register(STOP_HOTKEY, () => {
    fetch(`${origin}/api/control/stop`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
      .catch(() => undefined)
  })
  if (!ok) console.warn(`Could not register ${STOP_HOTKEY} (in use by another app)`)
}

/** Native folder picker for granting ACE access. Answers only the ACE page itself. */
function registerIpc(origin) {
  ipcMain.handle('ace:pick-folder', async (event) => {
    let senderOrigin = ''
    try {
      senderOrigin = new URL(event.senderFrame.url).origin
    } catch {
      return null
    }
    if (!mainWindow || event.sender !== mainWindow.webContents || senderOrigin !== origin) return null
    const r = await dialog.showOpenDialog(mainWindow, {
      title: 'Grant ACE access to a folder',
      properties: ['openDirectory'],
    })
    return r.canceled || !r.filePaths.length ? null : r.filePaths[0]
  })
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 880,
    minWidth: 960,
    minHeight: 620,
    backgroundColor: '#04070c',
    title: 'A.C.E. — Advanced Cognitive Entity',
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, '..', 'preload', 'preload.js'),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: false,
      devTools: DEV,
    },
  })
  mainWindow.once('ready-to-show', () => mainWindow.show())
  await mainWindow.loadURL(splashHtml('Initialising core systems…'))

  if (!fs.existsSync(DIST_INDEX)) {
    await mainWindow.loadURL(
      splashHtml('The UI has not been built yet.\nRun: cd frontend && npm run build\n(or scripts\\setup.ps1)', true),
    )
    return
  }

  const logFile = path.join(app.getPath('userData'), 'backend.log')
  backend = new Backend({ logFile })
  backend.onExit = (code) => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      void mainWindow.loadURL(splashHtml(`The ACE core stopped unexpectedly (exit ${code}).\nLog: ${logFile}`, true))
    }
  }

  try {
    await backend.start()
  } catch (err) {
    await mainWindow.loadURL(splashHtml(`Could not start the ACE core.\n${err.message}`, true))
    return
  }

  hardenSession(backend.origin, backend.token)
  lockNavigation(mainWindow, backend.origin)
  registerIpc(backend.origin)
  registerEmergencyStop(backend.origin, backend.token)
  await mainWindow.loadURL(`${backend.origin}/`)
}

app.whenReady().then(() => {
  if (!DEV) Menu.setApplicationMenu(null)
  void createWindow()
})

app.on('second-instance', () => {
  if (mainWindow) {
    if (mainWindow.isMinimized()) mainWindow.restore()
    mainWindow.focus()
  }
})

app.on('window-all-closed', () => app.quit())
app.on('before-quit', () => backend?.stop())
app.on('will-quit', () => globalShortcut.unregisterAll())
process.on('exit', () => backend?.stop())

process.on('uncaughtException', (err) => {
  dialog.showErrorBox('A.C.E. error', String(err?.stack || err))
})
