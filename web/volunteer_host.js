"use strict";
// One stable, random browser identifier per installation. No API for reading
// arbitrary keys, URLs, paths or messages on behalf of the sandbox.
const workerFrame = document.querySelector("iframe");
window.addEventListener("message", event => {
  if (event.source !== workerFrame.contentWindow || event.origin !== "null" ||
      event.data !== "start:wordbricks" || window.top !== window.self) return;
  let id = "";
  try {
    const key = "wordbricks.volunteer.v1";
    id = localStorage.getItem(key);
    if (!id) {
      id = Array.from(crypto.getRandomValues(new Uint8Array(32)), b => b.toString(16).padStart(2, "0")).join("");
      localStorage.setItem(key, id);
    }
    if (!/^[0-9a-f]{64}$/.test(id)) id = "";
  } catch { id = ""; }
  workerFrame.contentWindow.postMessage({id}, "*");
});
