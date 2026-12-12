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

contextBridge.exposeInMainWorld("desktopReauth", {
  begin: flowId => ipcRenderer.invoke("reauth:begin", { flowId }),
  verify: (flowId, attemptId, scans) => ipcRenderer.invoke(
    "reauth:verify",
    scans === undefined ? { flowId, attemptId } : { flowId, attemptId, scans }
  ),
  cancel: flowId => ipcRenderer.invoke("reauth:cancel", { flowId }),
  finish: (flowId, attemptId) => ipcRenderer.invoke("reauth:finish", { flowId, attemptId }),
})

contextBridge.exposeInMainWorld("desktopVault", {
  status: () => ipcRenderer.invoke("vault:status"),
  create: master_password => ipcRenderer.invoke("vault:create", { master_password }),
  unlock: master_password => ipcRenderer.invoke("vault:unlock", { master_password }),
  lock: () => ipcRenderer.invoke("vault:lock"),
  list: () => ipcRenderer.invoke("vault:list"),
  get: record_id => ipcRenderer.invoke("vault:get", { record_id }),
  add: fields => ipcRenderer.invoke("vault:add", fields),
  update: (record_id, fields) => ipcRenderer.invoke("vault:update", { ...fields, record_id }),
  delete: record_id => ipcRenderer.invoke("vault:delete", { record_id }),
  onInvalidated: callback => {
    const listener = (_event, code) => callback(code);
    ipcRenderer.on("vault:invalidated", listener);
    return () => ipcRenderer.removeListener("vault:invalidated", listener);
  },
})
