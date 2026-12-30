// LC Krea2 Box Prompt 🔲: with LoRA per box on, one LoRA row per box of LC Bounding Boxes. The rows follow the boxes live: draw, delete or rename
// a box there and the list here changes with it, and a LoRA stays with its box when another one is deleted. Picker,
// strength control and trigger words are LC LoRA Loader's own (window.LC123LoraUI). Rows live in the hidden lora_rows
// widget as [{on, lora, strength}], in box order. Real HTML in one DOM widget, so it works in Nodes 2.0 too.
import { app } from "../../scripts/app.js";
import { lcApplyLaunchColor } from "./lc_color.js";
import { boxesInto } from "./lc_bounding_boxes.js";

const TYPE = "LCKrea2BoxPrompt";
const ROW_H = 28;
const PAD = 8;
const LINE_H = 22;
const MIN_W = 420;
const TEXT_MIN = 56; // the prompt box: three lines, drag the node taller for more
const TEXT_WIRED = 20; // with a prompt wired in there is nothing to type: one input line

const W = (node, name) => (node.widgets || []).find((w) => w?.name === name);

function getRows(node) {
  try {
    const v = JSON.parse(W(node, "lora_rows")?.value || "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

function setRows(node, rows) {
  const w = W(node, "lora_rows");
  if (w) w.value = JSON.stringify(rows);
  render(node);
  try {
    app.extensionManager?.workflow?.activeWorkflow?.changeTracker?.checkState?.();
  } catch {
    // an older ComfyUI without the change tracker: nothing to tell
  }
}

const wired = (node) => (node.inputs || []).find((i) => i?.widget?.name === "prompt")?.link != null;
const lorasOn = (node) => !!W(node, "lora_per_box")?.value;
const blank = () => ({ on: true, lora: "", strength: 1 });
const print = (b) => JSON.stringify([b.x, b.y, b.w, b.h, b.name, b.desc]);

/** The rows for a new list of boxes: a row goes with its own box, found again as the same object or by its content.
 * After a load nothing is known yet, so the saved order counts. */
function follow(rows, before, boxes) {
  if (!before) return boxes.map((_, i) => rows[i] || blank());
  const left = new Map(before.map((b, i) => [i, b]));
  const from = boxes.map((b) => {
    for (const [i, old] of left) if (old.box === b) return left.delete(i), i;
    return -1;
  });
  boxes.forEach((b, k) => {
    if (from[k] >= 0) return;
    for (const [i, old] of left) if (old.print === print(b)) return left.delete(i), (from[k] = i);
  });
  return from.map((i) => rows[i] || blank());
}

function sync(node) {
  const st = node._lcPp;
  if (!st || app.configuringGraph) return;
  if (st.wired !== wired(node)) {
    st.wired = wired(node);
    render(node);
  }
  const live = boxesInto(node, "elements");
  const boxes = live || st.lastRun || [];
  const sig = JSON.stringify(boxes.map((b) => [print(b), b.type, b.kind]));
  const same = st.before && st.before.length === boxes.length && st.before.every((o, i) => o.box === boxes[i]);
  if (same && sig === st.sig) return;
  const rows = getRows(node);
  // no boxes to read (unplugged, or a source that only shows them after a run): the saved rows stay as they are
  const next = live || boxes.length ? follow(rows, st.before, boxes) : rows;
  st.before = live || boxes.length ? boxes.map((b) => ({ box: b, print: print(b) })) : null;
  st.boxes = boxes;
  st.sig = sig;
  if (JSON.stringify(next) !== JSON.stringify(rows)) setRows(node, next);
  else render(node);
}

function askFit(node) {
  const st = node._lcPp;
  const api = window.LC123LoraFit;
  if (!st || !api || !lorasOn(node) || node.mode === 2 || node.mode === 4) return;
  const loras = [...new Set(getRows(node).map((r) => r.lora).filter(Boolean))];
  const model = loras.length ? api.modelFor(node) : null;
  const sig = model ? JSON.stringify([model, loras]) : "";
  if (sig === st.fitSig) return;
  st.fitSig = sig;
  st.fits = {};
  if (!sig) return render(node);
  api
    .fits(model, loras)
    .then((fits) => {
      if (st.fitSig !== sig) return;
      st.fits = fits;
      render(node);
    })
    .catch((e) => console.warn("[LC Krea2 Box Prompt] LoRA check:", e));
}

function el(tag, css, props = {}) {
  const e = document.createElement(tag);
  e.style.cssText = css;
  return Object.assign(e, props);
}

const BTN =
  "flex:0 0 20px;width:20px;height:20px;line-height:18px;padding:0;background:#2a2a2a;border:1px solid #444;border-radius:4px;cursor:pointer;";

function makeRow(node, box, index) {
  const row = getRows(node)[index] || blank();
  const ui = window.LC123LoraUI;
  const change = (patch) => {
    const rows = getRows(node);
    rows[index] = { ...blank(), ...rows[index], ...patch };
    setRows(node, rows);
  };
  const line = el("div", `height:${ROW_H}px;flex:0 0 ${ROW_H}px;display:flex;align-items:center;gap:4px;padding:0 ${PAD}px;box-sizing:border-box;`);
  const person = box.type === "character" || (box.type !== "text" && !!row.lora);
  const who = el("div", "flex:0 0 112px;width:112px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;user-select:none;", {
    textContent: `${index + 1} ${box.type === "text" ? "🔤" : person ? "👤" : "📦"} ${box.name || "object"}`,
    title:
      (box.desc || "No description yet. Describe them in LC Bounding Boxes, the LoRA's trigger word included.") +
      (box.type === "text" || person ? "" : "\n\nThis box is an object. For a person, set it to character in LC Bounding Boxes."),
  });
  if (!box.desc) who.style.color = "#e8b84a";
  line.append(who);
  if (box.type === "text" || box.kind === "remove") {
    line.append(el("div", "color:#888;", { textContent: box.kind === "remove" ? "removed, no LoRA" : "text, no LoRA" }));
    return line;
  }
  const on = el("input", "flex:0 0 auto;", { type: "checkbox", checked: row.on !== false, title: "Use this LoRA", disabled: !row.lora });
  on.addEventListener("change", () => change({ on: on.checked }));
  const picker = el(
    "div",
    "flex:1 1 auto;min-width:0;background:#1e1e1e;border:1px solid #444;border-radius:4px;padding:2px 6px;cursor:pointer;" +
      `white-space:nowrap;overflow:hidden;text-overflow:ellipsis;user-select:none;color:${row.lora ? "#ddd" : "#888"};`,
    { textContent: row.lora ? row.lora.replace(/\\/g, "/").split("/").pop() : "pick a LoRA", title: row.lora || "No LoRA: this one is made from the description alone." },
  );
  picker.addEventListener("click", (e) => {
    e.stopPropagation();
    ui?.pickLora(picker, () => getRows(node)[index]?.lora, (name) => change({ lora: name, on: true }));
  });
  if (row.lora) {
    ui?.getLoraList().then((list) => {
      if (list.length && !list.includes(row.lora)) picker.textContent += "  [missing]";
    });
  }
  line.append(on);
  const fit = row.lora && node._lcPp.fits?.[row.lora];
  if (fit?.warn) line.append(el("span", "flex:0 0 auto;cursor:help;font-size:13px;", { textContent: "⚠️", title: fit.tip }));
  line.append(picker);
  if (!row.lora) return line;
  const strength = ui?.makeStrength(
    () => Number(getRows(node)[index]?.strength ?? 1),
    (v) => change({ strength: v }),
  );
  if (strength) line.append(strength.wrap);
  if (ui?.infoEnabled()) {
    const info = el("button", `${BTN}color:#9cf;`, { type: "button", textContent: "ℹ", title: "Trigger words (from the file's own metadata)" });
    info.addEventListener("click", (e) => {
      e.stopPropagation();
      ui.showInfoPopover(info, row.lora);
    });
    line.append(info);
  }
  const clear = el("button", `${BTN}color:#e88;`, { type: "button", textContent: "✕", title: "No LoRA for this one" });
  clear.addEventListener("click", () => change({ lora: "", strength: 1 }));
  line.append(clear);
  return line;
}

/** Rows shown. Right after a load the boxes are not known yet: the saved rows count, because the saved node size already
 * has room for them (counting one row made the node taller on every load). */
const rowCount = (node) => node._lcPp?.boxes?.length || getRows(node).length || 1;
const height = (node) => PAD * 2 + (lorasOn(node) ? rowCount(node) * ROW_H : 0) + LINE_H;

function render(node) {
  const st = node._lcPp;
  if (!st) return;
  st.host.replaceChildren();
  if (!lorasOn(node)) {
    // off: no rows, the picks stay saved
  } else if (st.boxes.length) st.boxes.forEach((b, i) => st.host.append(makeRow(node, b, i)));
  else {
    const saved = getRows(node).filter((r) => r.lora).length;
    st.host.append(
      el("div", `height:${ROW_H}px;line-height:${ROW_H}px;padding:0 ${PAD}px;color:#999;`, {
        textContent: saved ? `Boxes show here after a run (${saved} LoRA${saved > 1 ? "s" : ""} saved).` : "Connect LC Bounding Boxes and draw a box per person.",
      }),
    );
  }
  st.info.textContent = st.said || "";
  st.info.title = st.said || "";
  const h = height(node);
  st.wrap.style.height = `${h}px`;
  // the node grows and shrinks by the rows shown, so the prompt box keeps its height
  const min = node.computeSize?.();
  const grow = st.shown == null || app.configuringGraph ? 0 : h - st.shown;
  st.shown = h;
  if (min && wired(node)) {
    if (Math.abs(node.size[1] - min[1]) > 0.5) node.setSize([node.size[0], min[1]]); // no text box to give the extra height to
  } else if (min && (grow || node.size[1] < min[1] - 0.5)) node.setSize([node.size[0], Math.max(min[1], node.size[1] + grow)]);
  node.setDirtyCanvas?.(true, true);
}

function attach(node) {
  if (node._lcPp) return;
  const w = W(node, "lora_rows");
  if (w) {
    w.type = "hidden";
    w.hidden = true;
    w.computeSize = () => [0, -4];
    if (w.options) w.options.hidden = true;
  }
  const text = W(node, "prompt");
  if (text?.options) {
    text.options.getMinHeight = () => (wired(node) ? TEXT_WIRED : TEXT_MIN);
    text.options.getMaxHeight = () => (wired(node) ? TEXT_WIRED : undefined);
  }
  const wrap = el("div", `width:100%;box-sizing:border-box;padding:${PAD}px 0;font:12px Arial,sans-serif;color:#ddd;display:flex;flex-direction:column;`);
  const host = el("div", "display:flex;flex-direction:column;");
  const info = el("div", `height:${LINE_H}px;line-height:${LINE_H}px;padding:0 ${PAD}px;color:#9a9;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;`);
  wrap.append(host, info);
  node._lcPp = { wrap, host, info, boxes: [], before: null, sig: null, fits: {}, fitSig: "", said: "", lastRun: null };
  const dom = node.addDOMWidget("box_loras", "LC_KREA2_BOX_PROMPT", wrap, {
    getMinHeight: () => height(node),
    getMaxHeight: () => height(node),
    serialize: false,
  });
  dom.serialize = false;
  dom.serializeValue = () => undefined;
  // the right side Parameters panel writes its own column width onto widgets it lists: always follow the node
  Object.defineProperty(dom, "width", { get: () => undefined, set: () => {}, configurable: true });
  const sw = W(node, "lora_per_box");
  if (sw) {
    const cb = sw.callback;
    sw.callback = function (...a) {
      const out = cb?.apply(this, a);
      node._lcPp.said = "";
      render(node);
      return out;
    };
  }
  render(node);
}

function eachNode(fn) {
  const root = app.rootGraph || app.graph;
  for (const g of [root, ...(root?.subgraphs?.values?.() || [])]) for (const n of g?._nodes || []) if (n._lcPp) fn(n);
}

app.registerExtension({
  name: "LC123.Krea2BoxPrompt",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData?.name !== TYPE) return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const r = created?.apply(this, arguments);
      lcApplyLaunchColor(this, "#6e5032");
      attach(this);
      const min = this.computeSize();
      this.setSize([Math.max(MIN_W, this.size[0]), Math.max(min[1], this.size[1])]);
      return r;
    };
    const configure = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function () {
      const r = configure?.apply(this, arguments);
      if (this._lcPp) Object.assign(this._lcPp, { before: null, sig: null, shown: height(this) });
      return r;
    };
    const executed = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function (msg) {
      const r = executed?.apply(this, arguments);
      const st = this._lcPp;
      if (!st) return r;
      st.said = msg?.lc_info?.[0] || "";
      try {
        st.lastRun = JSON.parse(msg?.lc_boxes?.[0] || "null");
      } catch {
        st.lastRun = null;
      }
      sync(this);
      render(this);
      return r;
    };
  },
  setup() {
    setInterval(() => eachNode(sync), 400);
    setInterval(() => eachNode(askFit), 1500);
    window.addEventListener("lc123-perf-changed", () => eachNode(render));
  },
});
