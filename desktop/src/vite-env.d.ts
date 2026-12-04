/// <reference types="vite/client" />

interface ViralCutBridge {
  openVideoFiles: () => Promise<string[]>;
  openVideoFolder: () => Promise<string[]>;
  selectOutputDir: () => Promise<string | null>;
  showInFolder: (targetPath: string) => Promise<boolean>;
  getBackendUrl: () => Promise<string>;
  getFilePath?: (file: File) => string;
}

interface Window {
  viralcut?: ViralCutBridge;
}
