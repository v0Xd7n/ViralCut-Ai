import { app, BrowserWindow, dialog, ipcMain, shell } from 'electron';
import { ChildProcess, execSync, spawn } from 'child_process';
import path from 'path';
import fs from 'fs';

let mainWindow: BrowserWindow | null = null;
let backendProcess: ChildProcess | null = null;
const BACKEND_URL = process.env.VIRALCUT_BACKEND_URL || 'http://127.0.0.1:8765';

function startBackendIfNeeded() {
  if (process.env.VIRALCUT_EXTERNAL_BACKEND === '1') return;

  const repoRoot = path.resolve(__dirname, '..', '..');
  const venvPython = path.join(repoRoot, 'backend', '.venv', 'Scripts', 'python.exe');
  const pythonBin = fs.existsSync(venvPython) ? venvPython : 'python';
  const backendDir = path.join(repoRoot, 'backend');

  if (!fs.existsSync(path.join(backendDir, 'app', 'main.py'))) {
    return;
  }

  // Write backend stdout/stderr directly to a log file so OS pipe buffers never fill up and deadlock uvicorn
  const storageDir = path.join(repoRoot, 'storage');
  fs.mkdirSync(storageDir, { recursive: true });
  const logFd = fs.openSync(path.join(storageDir, 'backend.log'), 'a');

  backendProcess = spawn(
    pythonBin,
    ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8765'],
    {
      cwd: backendDir,
      stdio: ['ignore', logFd, logFd],
      windowsHide: true,
    }
  );
  fs.closeSync(logFd);

  backendProcess.on('error', (err) => {
    console.error('Failed to spawn ViralCut backend:', err.message);
  });
}

function stopBackendProcess() {
  if (!backendProcess || !backendProcess.pid) return;
  const pid = backendProcess.pid;
  backendProcess = null;
  try {
    if (process.platform === 'win32') {
      execSync(`taskkill /pid ${pid} /T /F`, { stdio: 'ignore' });
    } else {
      process.kill(pid, 'SIGTERM');
    }
  } catch {
    // ignore if already exited
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1520,
    height: 940,
    minWidth: 1180,
    minHeight: 740,
    backgroundColor: '#090b10',
    title: 'ViralCut AI Studio',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    mainWindow.loadURL(devUrl);
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'dist', 'index.html'));
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(() => {
  startBackendIfNeeded();
  createWindow();

  ipcMain.handle('dialog:openFiles', async () => {
    const res = await dialog.showOpenDialog({
      title: 'Import Video Files',
      properties: ['openFile', 'multiSelections'],
      filters: [
        {
          name: 'Video Files',
          extensions: ['mp4', 'mov', 'mkv', 'avi', 'webm', 'm4v', 'flv', 'wmv', 'ts'],
        },
        { name: 'All Files', extensions: ['*'] },
      ],
    });
    return res.canceled ? [] : res.filePaths;
  });

  ipcMain.handle('dialog:openFolder', async () => {
    const res = await dialog.showOpenDialog({
      title: 'Import Video Folder',
      properties: ['openDirectory'],
    });
    return res.canceled ? [] : res.filePaths;
  });

  ipcMain.handle('dialog:selectOutputDir', async () => {
    const res = await dialog.showOpenDialog({
      title: 'Select Export Output Directory',
      properties: ['openDirectory', 'createDirectory'],
    });
    return res.canceled ? null : res.filePaths[0];
  });

  ipcMain.handle('shell:openPath', async (_event, targetPath: string) => {
    if (typeof targetPath === 'string' && targetPath.trim()) {
      await shell.showItemInFolder(targetPath);
      return true;
    }
    return false;
  });

  ipcMain.handle('app:getBackendUrl', () => BACKEND_URL);
});

app.on('window-all-closed', () => {
  stopBackendProcess();
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
