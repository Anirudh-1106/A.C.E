// Manages the lifecycle of the local Python backend process.
'use strict'

const { spawn, execFile } = require('node:child_process')
const crypto = require('node:crypto')
const fs = require('node:fs')
const net = require('node:net')
const path = require('node:path')

const REPO_DIR = path.resolve(__dirname, '..', '..')
const BACKEND_DIR = path.join(REPO_DIR, 'backend')

function findPython() {
  if (process.env.ACE_PYTHON) return process.env.ACE_PYTHON
  const venv = path.join(BACKEND_DIR, '.venv', 'Scripts', 'python.exe')
  if (fs.existsSync(venv)) return venv
  const posix = path.join(BACKEND_DIR, '.venv', 'bin', 'python')
  if (fs.existsSync(posix)) return posix
  return null
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer()
    srv.unref()
    srv.on('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address()
      srv.close(() => resolve(port))
    })
  })
}

async function waitForHealth(url, timeoutMs, isAlive) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (!isAlive()) return false
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(1500) })
      if (res.ok) return true
    } catch {
      /* not up yet */
    }
    await new Promise((r) => setTimeout(r, 300))
  }
  return false
}

class Backend {
  constructor({ logFile }) {
    this.logFile = logFile
    this.proc = null
    this.port = null
    // Per-launch secret. It lives only in this process and the backend's env,
    // never in the renderer.
    this.token = crypto.randomBytes(32).toString('base64url')
    this.onExit = null
    this.stopping = false
  }

  get origin() {
    return `http://127.0.0.1:${this.port}`
  }

  async start() {
    const python = findPython()
    if (!python) throw new Error('Python environment not found. Run scripts\\setup.ps1 first.')
    this.port = await freePort()

    const log = fs.createWriteStream(this.logFile, { flags: 'a' })
    log.write(`\n===== ACE backend start ${new Date().toISOString()} port=${this.port} =====\n`)

    this.proc = spawn(python, ['-m', 'app'], {
      cwd: BACKEND_DIR,
      env: {
        ...process.env,
        ACE_PORT: String(this.port),
        ACE_HOST: '127.0.0.1',
        ACE_API_TOKEN: this.token,
        PYTHONUNBUFFERED: '1',
        PYTHONIOENCODING: 'utf-8',
        ACE_PARENT_WATCH: '1',
      },
      windowsHide: true,
      // stdin stays open as a lifeline: the backend exits when it closes.
      stdio: ['pipe', 'pipe', 'pipe'],
    })
    this.proc.stdout.pipe(log)
    this.proc.stderr.pipe(log)
    this.proc.on('exit', (code, signal) => {
      log.write(`===== backend exited code=${code} signal=${signal} =====\n`)
      const wasStopping = this.stopping
      this.proc = null
      if (!wasStopping && this.onExit) this.onExit(code)
    })

    const ok = await waitForHealth(`${this.origin}/api/health`, 60000, () => this.proc !== null)
    if (!ok) {
      this.stop()
      throw new Error(`Backend did not become healthy. See log: ${this.logFile}`)
    }
  }

  stop() {
    if (!this.proc) return
    this.stopping = true
    const pid = this.proc.pid
    if (process.platform === 'win32') {
      // Kill the whole process tree (uvicorn + worker threads).
      execFile('taskkill', ['/pid', String(pid), '/T', '/F'], () => undefined)
    } else {
      this.proc.kill('SIGTERM')
    }
  }
}

module.exports = { Backend, REPO_DIR }
