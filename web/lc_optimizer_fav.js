// ♥ favorites for the LC Optimizer and LC Dual Optimizer file pickers.
// Saved in the ComfyUI settings (LC.Optimizer.Favorites), per base model and file part, so they follow you across workflows.
// Lonecat's releases start out as favorites (they download on first use); turning one off takes it out of the list.
import { app } from "../../scripts/app.js";

export const FAV_ID = "LC.Optimizer.Favorites";
export const FAV_SETTING = { id: FAV_ID, name: "LC Optimizer favorites", type: "hidden", defaultValue: {} };
const key = (base, role) => `${base}|${role}`;
const offKey = (base) => `${base}|releases_off`;

function all() {
  try { return app.extensionManager?.setting?.get(FAV_ID) || {}; } catch { return {}; }
}
async function save(next) { await app.extensionManager.setting.set(FAV_ID, next); }

export const favList = (base, role) => all()[key(base, role)] || [];
export const isFav = (base, role, file) => favList(base, role).includes(file);
export async function toggleFav(base, role, file) {
  const a = { ...all() }, k = key(base, role), list = a[k] || [];
  a[k] = list.includes(file) ? list.filter((f) => f !== file) : [...list, file];
  if (!a[k].length) delete a[k];
  await save(a);
}

// releases: on unless turned off
export const releaseOn = (base, label) => !(all()[offKey(base)] || []).includes(label);
export async function toggleRelease(base, label) {
  const a = { ...all() }, k = offKey(base), off = a[k] || [];
  a[k] = off.includes(label) ? off.filter((l) => l !== label) : [...off, label];
  if (!a[k].length) delete a[k];
  await save(a);
}

// the heart at the end of a picker row
export function heart(on, onToggle, title) {
  const h = document.createElement("span");
  h.textContent = on ? "♥" : "♡";
  h.title = title || (on ? "Remove from favorites" : "Add to favorites (shows at the top for this base model)");
  h.style.cssText = `margin-left:auto;padding:0 4px;font-size:15px;color:${on ? "#ff6b8a" : "#6b7584"};flex:none;cursor:pointer`;
  h.onclick = async (e) => { e.stopPropagation(); await onToggle(); };
  return h;
}
