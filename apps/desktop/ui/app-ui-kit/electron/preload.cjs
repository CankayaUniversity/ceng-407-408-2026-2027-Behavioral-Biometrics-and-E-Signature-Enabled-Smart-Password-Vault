const { contextBridge, ipcRenderer } = require("electron")

contextBridge.exposeInMainWorld("enrollment", {
  register: (data) => ipcRenderer.invoke("enrollment:register", data),
  complete: () => ipcRenderer.invoke("enrollment:complete"),
  cancel: () => ipcRenderer.invoke("enrollment:cancel"),
})

contextBridge.exposeInMainWorld("behavior", {
  play: (action, consent) => ipcRenderer.invoke("behavior:play", { action, consent }),
  pause: () => ipcRenderer.invoke("behavior:pause"),
  logout: () => ipcRenderer.invoke("behavior:logout"),
  deleteProfile: () => ipcRenderer.invoke("behavior:delete"),
})

contextBridge.exposeInMainWorld("liveBehavior", {
  login: scanSuccess => ipcRenderer.invoke("live-behavior:login", { scanSuccess }),
  status: () => ipcRenderer.invoke("live-behavior:status"),
  start: (mode, consent) => ipcRenderer.invoke("live-behavior:start", { mode, consent }),
  samples: samples => ipcRenderer.invoke("live-behavior:samples", { samples }),
  pause: () => ipcRenderer.invoke("live-behavior:pause"),
  finish: () => ipcRenderer.invoke("live-behavior:finish"),
  logout: () => ipcRenderer.invoke("live-behavior:logout"),
  deleteProfile: () => ipcRenderer.invoke("live-behavior:delete"),
})

contextBridge.exposeInMainWorld("desktopAuth", {
  begin: () => ipcRenderer.invoke("auth:begin"),
  complete: scanSuccess => ipcRenderer.invoke("auth:complete", { scanSuccess }),
  status: () => ipcRenderer.invoke("auth:status"),
  logout: () => ipcRenderer.invoke("auth:logout"),
  onInvalidated: callback => {
    const listener = () => callback();
    ipcRenderer.on("auth:invalidated", listener);
    return () => ipcRenderer.removeListener("auth:invalidated", listener);
  },
})
