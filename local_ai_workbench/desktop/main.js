const { app, BrowserWindow, dialog, shell } = require('electron');
const { spawn } = require('child_process');
const net = require('net');
const path = require('path');
const fs = require('fs');

const PROJECT_DIR = path.resolve(__dirname, '..');
const APP_URL = 'http://127.0.0.1:8765';
const ICON = path.join(__dirname, 'icon.ico');

// 定位后端脚本：优先用 paths.json 里的绝对路径（打包后 __dirname 是 resources/app，
// 相对层级不可靠）；没有则用开发态相对路径。
// 安装后的资源目录：electron-builder 把 backend/ 和 python/ 放进 resources/
const RES_DIR = process.resourcesPath || path.resolve(__dirname, '..');

function loadPaths() {
  // 1) 安装包模式：resources/backend 下随包携带的后端
  const bundleWorkbench = path.join(RES_DIR, 'backend', 'local_ai_workbench', 'server.py');
  const bundlePanel = path.join(RES_DIR, 'backend', 'whalenet_local_panel', 'server.py');
  if (fs.existsSync(bundleWorkbench)) {
    return { server: bundleWorkbench, panel: fs.existsSync(bundlePanel) ? bundlePanel : null, bundled: true };
  }
  // 2) 开发模式：paths.json 里的本机路径
  const candidates = [
    path.join(__dirname, 'paths.json'),
    path.join(PROJECT_DIR, 'desktop', 'paths.json'),
  ];
  for (const f of candidates) {
    try {
      const d = JSON.parse(fs.readFileSync(f, 'utf-8'));
      if (d.workbench_server && fs.existsSync(d.workbench_server)) {
        return {
          server: d.workbench_server,
          panel: d.panel_server && fs.existsSync(d.panel_server) ? d.panel_server : null,
          bundled: false,
        };
      }
    } catch (_) { /* try next */ }
  }
  return {
    server: path.join(PROJECT_DIR, 'server.py'),
    panel: fs.existsSync(path.resolve(PROJECT_DIR, '..', 'whalenet_local_panel', 'server.py'))
      ? path.resolve(PROJECT_DIR, '..', 'whalenet_local_panel', 'server.py')
      : null,
    bundled: false,
  };
}
const PATHS = loadPaths();
const SERVER_SCRIPT = PATHS.server;
const PANEL_SCRIPT = PATHS.panel;
const PANEL_DIR = PANEL_SCRIPT ? path.dirname(PANEL_SCRIPT) : '';

let serverProcess = null;
let panelProcess = null;
let mainWindow = null;
let splashWindow = null;
const SPLASH_START = Date.now();

function createSplash() {
  splashWindow = new BrowserWindow({
    width: 420,
    height: 460,
    frame: false,
    resizable: false,
    transparent: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    center: true,
    icon: ICON,
    backgroundColor: '#0e1420',
    webPreferences: { nodeIntegration: true, contextIsolation: false },
  });
  splashWindow.loadFile(path.join(__dirname, 'splash.html'));
  splashWindow.on('closed', () => { splashWindow = null; });
}

function splash(text, quip, done = false) {
  if (splashWindow && !splashWindow.isDestroyed()) {
    splashWindow.webContents.send('splash-status', { text, quip, done });
  }
}

async function closeSplash() {
  // 至少展示 2.8 秒：既让动画完整播完，也避免秒开时闪一下
  const left = 2800 - (Date.now() - SPLASH_START);
  if (left > 0) await new Promise(r => setTimeout(r, left));
  if (splashWindow && !splashWindow.isDestroyed()) splashWindow.close();
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.show();
}

function isLocal(url) {
  try {
    const u = new URL(url);
    return ['127.0.0.1:', 'localhost:', 'file:'].some(prefix => u.href.startsWith(prefix));
  } catch (_) {
    return false;
  }
}

function pingServer() {
  return new Promise(resolve => {
    const socket = net.connect(8765, '127.0.0.1');
    const done = ok => { socket.destroy(); resolve(ok); };
    socket.once('connect', () => done(true));
    socket.once('error', () => done(false));
    socket.setTimeout(1000, () => done(false));
  });
}

function pythonCommand(script) {
  // 安装包模式：用随包携带的 Python，干净电脑无需预装
  if (PATHS.bundled) {
    const exe = path.join(RES_DIR, 'python', 'pythonw.exe');
    if (fs.existsSync(exe)) return { cmd: exe, args: [script] };
    const fallback = path.join(RES_DIR, 'python', 'python.exe');
    if (fs.existsSync(fallback)) return { cmd: fallback, args: [script] };
  }
  // 开发模式：本机 Python 3.12
  const localAppData = process.env.LOCALAPPDATA || '';
  const pythonw = path.join(localAppData, 'Programs', 'Python', 'Python312', 'pythonw.exe');
  if (fs.existsSync(pythonw)) return { cmd: pythonw, args: [script] };
  return { cmd: 'py', args: ['-3.12', script] };
}

function pingPort(port) {
  return new Promise(resolve => {
    const socket = net.connect(port, '127.0.0.1');
    const done = ok => { socket.destroy(); resolve(ok); };
    socket.once('connect', () => done(true));
    socket.once('error', () => done(false));
    socket.setTimeout(1000, () => done(false));
  });
}

async function ensureServer() {
  if (await pingServer()) return true;
  const { cmd, args } = pythonCommand(SERVER_SCRIPT);
  serverProcess = spawn(cmd, args, {
    cwd: PROJECT_DIR,
    detached: false,
    stdio: 'ignore',
  });
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (await pingServer()) return true;
    await new Promise(r => setTimeout(r, 400));
  }
  return false;
}

// 部署面板是可选模块：依赖缺失时不影响主工作台启动，仅面板页显示离线。
async function ensurePanel() {
  if (await pingPort(9100)) return true;
  if (!PANEL_SCRIPT || !fs.existsSync(PANEL_SCRIPT)) return false;
  const { cmd, args } = pythonCommand(PANEL_SCRIPT);
  panelProcess = spawn(cmd, args, {
    cwd: PANEL_DIR,
    detached: false,
    stdio: 'ignore',
  });
  const deadline = Date.now() + 30000;
  while (Date.now() < deadline) {
    if (await pingPort(9100)) return true;
    await new Promise(r => setTimeout(r, 400));
  }
  return false;
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1380,
    height: 880,
    minWidth: 1040,
    minHeight: 700,
    title: '鲸网 · 本地 AI 工作台',
    icon: ICON,
    backgroundColor: '#0b0f14',
    show: false,
    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      sandbox: true,
    },
  });

  mainWindow.loadURL(APP_URL);
  mainWindow.once('ready-to-show', () => closeSplash());

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isLocal(url)) return { action: 'allow' };
    shell.openExternal(url);
    return { action: 'deny' };
  });
  mainWindow.webContents.on('will-navigate', (event, url) => {
    if (!isLocal(url)) {
      event.preventDefault();
      shell.openExternal(url);
    }
  });

  mainWindow.on('closed', () => { mainWindow = null; });
}

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    createSplash();
    splash('正在把小鲸鱼从海里捞出来…', '「嘴上说不急，其实已经在加载了」');

    const ok = await ensureServer();
    if (!ok) {
      if (splashWindow && !splashWindow.isDestroyed()) splashWindow.close();
      dialog.showErrorBox('启动失败', '本地服务未能启动。请确认 Python 3.12 可用，且 8765 端口未被占用。');
      app.quit();
      return;
    }
    splash('小鲸鱼正在翻箱倒柜找模型…', '「找找模型、找找显存，别催」');

    // 面板是可选模块：后台启动，不阻塞主窗口出现
    ensurePanel();

    splash('好了好了，醒了醒了', '「醒了醒了，我去干活了」', true);
    createWindow();
    // 兜底：ready-to-show 因缓存未触发时也要收起开屏
    setTimeout(() => {
      if (mainWindow && !mainWindow.isVisible()) closeSplash();
    }, 5000);
  });

  app.on('window-all-closed', () => {
    if (serverProcess) {
      try { serverProcess.kill(); } catch (_) { /* ignore */ }
    }
    if (panelProcess) {
      try { panelProcess.kill(); } catch (_) { /* ignore */ }
    }
    app.quit();
  });
}
