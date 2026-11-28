/**
 * LC Stop: a breakpoint you can wire anywhere.
 *
 * - The socket takes the type of what feeds it (or of what it feeds, when only the output is wired) and goes back to
 *   "any" when both sides are free. Once the workflow has loaded, an output link that no longer fits is dropped.
 * - With enable on, the right end of the title bar holds a button: pause bars while idle, a play arrow under the
 *   pointer. A click continues the stopped run through lc_continue.js (the last run's seeds, so everything above the
 *   stop comes from the cache).
 */
import { app } from "../../scripts/app.js";
import { lcContinue } from "./lc_continue.js";

const RED = "#963232";
const ANY = "*";
const BUTTON = 30; // width of the title-bar button, px
const WIDTH = 140;

const linkById = (graph, id) => (id == null || !graph ? null : graph.links?.get ? graph.links.get(id) : graph.links?.[id]);
const graphOf = (node) => node.graph ?? app.graph;

/** The type the stop should carry now: its input's source first, then the first typed output link, else any. */
function wantedType(node) {
  const graph = graphOf(node);
  const feed = linkById(graph, node.inputs?.[0]?.link);
  if (feed) {
    const source = graph.getNodeById(feed.origin_id);
    const type = source?.outputs?.[feed.origin_slot]?.type;
    if (type && type !== ANY) return type;
  }
  for (const id of node.outputs?.[0]?.links ?? []) {
    const type = linkById(graph, id)?.type;
    if (type && type !== ANY) return type;
  }
  return ANY;
}

function applyType(node) {
  if (!node.inputs?.[0] || !node.outputs?.[0]) return;
  const graph = graphOf(node);
  const type = wantedType(node);
  node.inputs[0].type = type;
  node.outputs[0].type = type;
  node.outputs[0].name = type === ANY ? "" : type;

  const feed = linkById(graph, node.inputs[0].link);
  const color = globalThis.LGraphCanvas?.link_type_colors?.[type];
  if (feed && color) feed.color = color;

  // only after loading: while a workflow is being built, links arrive in any order
  if (!node.lcStopReady || type === ANY || !node.inputs[0].link) return;
  for (const id of [...(node.outputs[0].links ?? [])]) {
    const link = linkById(graph, id);
    if (link && link.type !== ANY && link.type !== type) graph.getNodeById(link.target_id)?.disconnectInput(link.target_slot);
  }
}

const isOn = (node) => (node.widgets?.find((w) => w.name === "enable")?.value ?? true) !== false;

/** The button's box in node space (the title bar sits at negative y). */
function buttonBox(node) {
  const titleH = globalThis.LiteGraph?.NODE_TITLE_HEIGHT ?? 30;
  const width = node.flags?.collapsed ? node._collapsed_width || globalThis.LiteGraph?.NODE_COLLAPSED_WIDTH || 80 : node.size[0];
  return { x: width - BUTTON - 4, y: -titleH + 3, w: BUTTON, h: titleH - 6 };
}

function drawButton(node, ctx) {
  const b = buttonBox(node);
  const cx = b.x + b.w / 2;
  const cy = b.y + b.h / 2;
  const s = Math.min(8, b.h / 2 - 2);
  ctx.save();
  ctx.fillStyle = node.color || RED;
  ctx.fillRect(b.x, b.y, b.w, b.h);
  ctx.fillStyle = node.mouseOver
    ? globalThis.LiteGraph?.NODE_SELECTED_TITLE_COLOR ?? "#fff"
    : node.boxcolor || globalThis.LiteGraph?.NODE_DEFAULT_BOXCOLOR || "#ccc";
  ctx.beginPath();
  if (node.mouseOver) {
    // play: one triangle pointing right
    ctx.moveTo(cx - s * 0.7, cy - s);
    ctx.lineTo(cx + s, cy);
    ctx.lineTo(cx - s * 0.7, cy + s);
    ctx.closePath();
  } else {
    // pause: two bars
    const barW = Math.max(3, s * 0.45);
    ctx.rect(cx - barW - 2, cy - s, barW, s * 2);
    ctx.rect(cx + 2, cy - s, barW, s * 2);
  }
  ctx.fill();
  ctx.restore();
}

function hitsButton(node, pos) {
  if (!pos) return false;
  const b = buttonBox(node);
  return pos[0] >= b.x && pos[0] <= b.x + b.w && pos[1] >= b.y && pos[1] <= b.y + b.h;
}

function setUp(node) {
  node.color = RED;
  node.bgcolor = RED;
  const chain = (name, fn) => {
    const before = node[name];
    node[name] = function (...args) {
      return fn.call(this, before, args);
    };
  };

  chain("onConnectionsChange", function (before, args) {
    const r = before?.apply(this, args);
    applyType(this);
    return r;
  });
  chain("onConfigure", function (before, args) {
    const r = before?.apply(this, args);
    // the graph's links exist once configure is done
    queueMicrotask(() => {
      this.lcStopReady = true;
      applyType(this);
    });
    return r;
  });
  chain("onAdded", function (before, args) {
    const r = before?.apply(this, args);
    applyType(this);
    if (!app.configuringGraph) this.lcStopReady = true; // dropped in by hand (a load sets it in onConfigure)
    return r;
  });
  chain("onDrawForeground", function (before, args) {
    const r = before?.apply(this, args);
    if (isOn(this)) drawButton(this, args[0]);
    return r;
  });
  chain("onMouseDown", function (before, args) {
    const [, pos] = args;
    if (isOn(this) && hitsButton(this, pos)) {
      lcContinue();
      return true;
    }
    return before ? before.apply(this, args) : false;
  });

  // one row, fixed width (wider only with the showOutputText property, as saved workflows expect)
  node.computeSize = function () {
    const name = this.properties?.showOutputText ? this.outputs?.[0]?.name || "" : "";
    const textW = name ? (globalThis.LiteGraph?.NODE_TEXT_SIZE ?? 14) * 0.6 * (name.length + 5) : 0;
    return [WIDTH + textW, (globalThis.LiteGraph?.NODE_SLOT_HEIGHT ?? 20) * 1.3];
  };
}

app.registerExtension({
  name: "LC123.Stop",
  beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== "LCStop") return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function (...args) {
      const r = created?.apply(this, args);
      setUp(this);
      return r;
    };
  },
});
