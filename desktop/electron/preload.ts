import { contextBridge, ipcRenderer, webUtils } from 'electron';

contextBridge.exposeInMainWorld('viralcut', {
  openVideoFiles: (): Promise<string[]> => ipcRenderer.invoke('dialog:openFiles'),
  openVideoFolder: (): Promise<string[]> => ipcRenderer.invoke('dialog:openFolder'),
  selectOutputDir: (): Promise<string | null> => ipcRenderer.invoke('dialog:selectOutputDir'),
  showInFolder: (targetPath: string): Promise<boolean> => ipcRenderer.invoke('shell:openPath', targetPath),
  getBackendUrl: (): Promise<string> => ipcRenderer.invoke('app:getBackendUrl'),
  getFilePath: (file: File): string => webUtils.getPathForFile(file),
});
