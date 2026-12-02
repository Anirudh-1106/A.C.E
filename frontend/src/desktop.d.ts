// Bridge exposed by the Electron preload (absent in a plain browser).
interface Window {
  aceDesktop?: {
    isDesktop: true
    platform: string
    pickFolder: () => Promise<string | null>
    emergencyStopHotkey: string
  }
}
