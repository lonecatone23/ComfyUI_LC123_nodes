/**
 * LC Last Image Holder — frontend
 * Clear button + default size. Does not re-run workflow on clear.
 */

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const NODE_TYPE = "LCLastImageHolder";
const DEFAULT_W = 300;
const DEFAULT_H = 420;

/** Copy text: the clipboard API, or a hidden text box + copy where the browser blocks that API. */
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (_) {}
  const ta = Object.assign(document.createElement("textarea"), { value: text });
  ta.style.cssText = "position: fixed; left: -9999px; top: 0; opacity: 0;";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (_) {}
  ta.remove();
  return ok;
}

/** The seed line: "seed 1234" for a held image, nothing when the image came without a seed or nothing is held. */
function showSeed(node, seed) {
  const el = node.__lcSeedEl;
  if (!el) return;
  node.__lcSeed = seed;
  el.textContent = seed ? `seed ${seed}` : "";
  el.title = seed ? "The seed of the held image. Click to copy." : "Wire the seed socket to see the held image's seed here.";
}

function clearNodePreview(node) {
  showSeed(node, "");
  if (node.imgs) node.imgs = [];
  if (node.imageIndex !== undefined) node.imageIndex = null;
  if (node.overwroteProperties) delete node.overwroteProperties;
  node.setDirtyCanvas?.(true, true);
  app.graph?.setDirtyCanvas?.(true, true);
}

/** Subgraph node ids the Python side (UNIQUE_ID) knows the node by: "parent:child" inside subgraphs, the plain
 * id at the root. Mirrors the frontend's own execution-path lookup (root graph -> subgraph nodes -> ...). */
function findSubgraphPath(graph, target, seen) {
  for (const n of graph?._nodes || graph?.nodes || []) {
    const sg = n?.subgraph;
    if (!sg || (typeof n.isSubgraphNode === "function" && !n.isSubgraphNode())) continue;
    if (sg === target) return [n.id];
    if (seen.has(sg)) continue;
    seen.add(sg);
    const sub = findSubgraphPath(sg, target, seen);
    if (sub) return [n.id, ...sub];
  }
  return null;
}

function executionIdOf(node) {
  const g = node.graph;
  const root = g?.rootGraph ?? app.rootGraph ?? app.graph;
  if (!g || !root || g === root) return String(node.id);
  const path = findSubgraphPath(root, g, new Set());
  return path ? [...path, node.id].join(":") : String(node.id);
}

app.registerExtension({
  name: "LC123.LastImageHolder",

  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_TYPE) return;

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      if (onNodeCreated) onNodeCreated.apply(this, arguments);

      this.color = "#324B4B";
      this.bgcolor = "#324B4B";
      this.size = [DEFAULT_W, DEFAULT_H];

      const node = this;

      const btn = node.addWidget("button", "Clear held image", "clear_btn", async () => {
        const nodeId = executionIdOf(node);
        try {
          const r = await api.fetchApi("/lc123/last_image_holder/clear", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ node_id: nodeId }),
          });
          if (!r.ok) console.warn("[LC Last Image Holder] clear API failed:", r.status);
        } catch (err) {
          console.warn("[LC Last Image Holder] clear API failed:", err);
        }
        clearNodePreview(node);
      });

      if (btn) {
        btn.tooltip =
          "Delete the stored image and clear the preview. Does not re-run the workflow.";
      }

      // the seed of the held image (from the seed socket), shown above the picture
      const seedEl = document.createElement("div");
      seedEl.style.cssText =
        "font: 12px sans-serif; color: var(--input-text, #ddd); opacity: 0.85; text-align: center; " +
        "padding: 2px 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; cursor: pointer;";
      node.__lcSeedEl = seedEl;
      // click: copy the seed
      seedEl.addEventListener("pointerdown", (e) => e.stopPropagation());
      seedEl.addEventListener("click", async (e) => {
        e.stopPropagation();
        const seed = node.__lcSeed;
        if (!seed) return;
        seedEl.textContent = (await copyText(seed)) ? "copied" : "copy failed";
        clearTimeout(node.__lcSeedT);
        node.__lcSeedT = setTimeout(() => showSeed(node, node.__lcSeed), 900);
      });
      const dom = node.addDOMWidget?.("lc_held_seed", "LC_HELD_SEED", seedEl, { serialize: false, getMinHeight: () => 20 });
      if (dom) {
        dom.serialize = false; // the frontend only skips a widget in widgets_values on this flag, not options.serialize
        Object.defineProperty(dom, "width", { get: () => undefined, set: () => {}, configurable: true });
      }
      showSeed(node, "");
    };

    const onExecuted = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (message) {
      if (onExecuted) onExecuted.apply(this, arguments);
      if (Array.isArray(message?.lc_seed)) showSeed(this, String(message.lc_seed[0] ?? ""));
      if (message && Array.isArray(message.images) && message.images.length === 0) {
        clearNodePreview(this);
      }
    };
  },
});

console.log("[LC123.LastImageHolder] ready");
