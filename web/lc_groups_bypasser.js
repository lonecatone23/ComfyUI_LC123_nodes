/**
 * LC Groups Bypasser
 * -----------------
 * Mirrors the working LC Bypasser control pattern, but targets groups.
 *
 * For each group in the graph:
 *   - One toggle widget  ("Enable <title>")
 *   - One BOOLEAN input  (named <title>) for optional remote control
 *
 * Toggle click  → bypass/enable nodes in THAT group only
 * BOOLEAN in    → locks that row (🔒) and drives it; other rows untouched
 *
 * Install:
 *   ComfyUI/custom_nodes/ComfyUI_LC123_nodes/web/lc_groups_bypasser.js
 * Hard-refresh (Ctrl+F5). Delete & re-add the node once.
 */

import { app } from "../../scripts/app.js";

const NODE_TYPE = "LC Groups Bypasser";
const MODE_ALWAYS = 0;
const MODE_BYPASS = 4;

function changeMode(node, mode) {
  if (!node || node.mode === mode) return;
  node.mode = mode;
  try {
    node.setDirtyCanvas?.(true, true);
  } catch (_) {}
}

function getLinkedOrigin(graph, input) {
  if (!input || input.link == null || !graph) return null;
  const link = graph.links?.[input.link];
  if (!link) return null;
  return graph.getNodeById?.(link.origin_id) || null;
}

function coerceBool(v) {
  if (v === true || v === false) return v;
  if (v === 1 || v === "1" || v === "true" || v === "yes" || v === "on") return true;
  if (v === 0 || v === "0" || v === "false" || v === "no" || v === "off") return false;
  return null;
}

function isInvertNode(node) {
  if (!node) return false;
  const s = `${node.type || ""} ${node.comfyClass || ""} ${node.title || ""}`.toLowerCase();
  return /invert|flip|negate|boolean.?not|not.?boolean|lcinvert/.test(s);
}

function readBooleanFromWidgets(origin) {
  if (!origin?.widgets?.length) return null;
  const preferred = ["value", "boolean", "boolean_value", "toggle", "enabled", "enable"];
  for (const name of preferred) {
    const w = origin.widgets.find((x) => x && x.name === name);
    if (!w) continue;
    const c = coerceBool(w.value);
    if (c !== null) return c;
    if (w.type === "toggle") return !!w.value;
  }
  for (const w of origin.widgets) {
    if (!w) continue;
    const c = coerceBool(w.value);
    if (c !== null) return c;
    if (w.type === "toggle") return !!w.value;
  }
  return null;
}

function resolveBoolean(graph, input, depth = 0) {
  if (!input || input.link == null || !graph || depth > 24) return null;
  const link = graph.links?.[input.link];
  if (!link) return null;
  const origin = graph.getNodeById?.(link.origin_id);
  if (!origin) return null;
  // a node with several value outputs (LC Control Panel) says what the wired output holds
  if (typeof origin.lcOutputValue === "function") {
    const v = origin.lcOutputValue(link.origin_slot);
    const c = v === undefined || v === null ? null : (typeof v === "number" ? v !== 0 : coerceBool(v));
    if (c !== null) return isInvertNode(origin) ? !c : c;
  }

  const invert = isInvertNode(origin);

  const boolIns = (origin.inputs || []).filter(
    (i) =>
      i &&
      (i.type === "BOOLEAN" ||
        i.type === "boolean" ||
        String(i.name || "").toLowerCase().includes("bool") ||
        String(i.name || "").toLowerCase() === "value")
  );
  for (const bi of boolIns) {
    if (bi.link == null) continue;
    const up = resolveBoolean(graph, bi, depth + 1);
    if (up !== null) return invert ? !up : up;
  }
  if (!boolIns.some((i) => i.link != null)) {
    for (const bi of origin.inputs || []) {
      if (!bi || bi.link == null) continue;
      const up = resolveBoolean(graph, bi, depth + 1);
      if (up !== null) return invert ? !up : up;
    }
  }

  const local = readBooleanFromWidgets(origin);
  if (local !== null) return invert ? !local : local;
  return null;
}

function readBooleanFromOrigin(origin) {
  return readBooleanFromWidgets(origin);
}

/**
 * The text on a toggle lives in its label, never its name. The new frontend keeps widget names in a registry and
 * silently refuses a rename onto a name another widget still holds, so renaming toggles as the group list shifts
 * left them showing the wrong group. Names stay fixed ("Enable 1", "Enable 2", ...); the label is what is drawn.
 */
function setToggleTitle(widget, title) {
  if (!widget) return;
  widget._lcNameClean = title;
  const text = widget._lcLocked ? "🔒 " + title : title;
  if (widget.label !== text) widget.label = text;
}

/** Same lock helper as LC Bypasser (lock shown in the label) */
function setWidgetLocked(widget, locked) {
  if (!widget) return;
  widget.disabled = !!locked;
  widget.readOnly = !!locked;
  widget._lcLocked = !!locked;
  const base = (widget._lcNameClean || widget.label || widget.name || "").replace(/^\s*🔒\s*/, "");
  setToggleTitle(widget, base);
}

/** Remove a widget so its name also leaves the frontend's registry */
function dropLastWidget(node) {
  const w = node.widgets[node.widgets.length - 1];
  if (typeof node.removeWidget === "function") {
    try {
      node.removeWidget(w);
      return;
    } catch (_) {}
  }
  node.widgets.pop();
}

function groupStableId(group) {
  if (!group) return "unknown";
  if (group.id != null && group.id !== "") return "id:" + String(group.id);
  if (!group._lcStableId) {
    group._lcStableId =
      "lcg_" +
      Math.random().toString(36).slice(2, 9) +
      "_" +
      String(group.title || "").slice(0, 24);
  }
  return group._lcStableId;
}

// links are a Map in newer frontends, a plain object in older ones
const linkOf = (graph, id) => graph?.getLink?.(id) ?? (graph?.links?.get ? graph.links.get(id) : graph?.links?.[id]);

// group -> the graph it was collected from (a subgraph's groups belong to that subgraph)
const groupGraph = new WeakMap();

function collectGroups(graph) {
  if (!graph) return [];
  const out = [];
  for (const g of graph._groups || graph.groups || []) {
    if (g) {
      groupGraph.set(g, graph);
      out.push(g);
    }
  }
  for (const n of graph._nodes || []) {
    if (n?.subgraph) {
      for (const g of collectGroups(n.subgraph)) out.push(g);
    }
  }
  return out;
}

function groupBounds(group) {
  if (group.bounding?.length >= 4) {
    return {
      x: group.bounding[0],
      y: group.bounding[1],
      w: group.bounding[2],
      h: group.bounding[3],
    };
  }
  if (group._bounding?.length >= 4) {
    return {
      x: group._bounding[0],
      y: group._bounding[1],
      w: group._bounding[2],
      h: group._bounding[3],
    };
  }
  const pos = group.pos || [0, 0];
  const size = group.size || [200, 200];
  return { x: pos[0], y: pos[1], w: size[0], h: size[1] };
}

function nodesInGroup(graph, group, self = null) {
  if (!group || !graph) return [];

  try {
    group.recomputeInsideNodes?.();
  } catch (_) {}

  const listed = (Array.isArray(group._nodes) && group._nodes.length ? group._nodes
    : Array.isArray(group.nodes) ? group.nodes : []).filter((n) => n && n !== self);
  // the frontend's member check uses each node's drawn box, which nodes that were never on screen do not have yet
  // (V27's prompt group came back empty right after load; nodes added off screen were left out even when the list
  // wasn't empty), so nodes whose centre sits in the group's area count too
  const { x, y, w, h } = groupBounds(group);
  const result = new Set(listed);
  if (!listed.length) {
    for (const node of graph._nodes || []) {
      if (!node || node === self) continue;
      const nx = node.pos?.[0] ?? 0;
      const ny = node.pos?.[1] ?? 0;
      const nw = node.size?.[0] ?? 0;
      const nh = node.size?.[1] ?? 0;
      if (nx + nw > x && nx < x + w && ny + nh > y && ny < y + h) result.add(node);
    }
  }
  for (const node of graph._nodes || []) {
    if (!node || node === self || result.has(node)) continue;
    const cx = (node.pos?.[0] ?? 0) + (node.flags?.collapsed ? 40 : (node.size?.[0] ?? 0) / 2);
    const cy = (node.pos?.[1] ?? 0) + (node.flags?.collapsed ? -10 : (node.size?.[1] ?? 0) / 2);
    if (cx > x && cx < x + w && cy > y && cy < y + h) result.add(node);
  }
  return [...result];
}

// Bypassers that can say "no" to a node (each file adds its live set). A section that is switched on asks them first,
// so a node another bypasser keeps off never wakes with its section.
const holderSets = [];

/** Every open workflow tab keeps its own nodes alive: only those of the workflow on screen may act on it. */
const onScreen = (n) => {
  const root = (g) => g?.rootGraph ?? g;
  return !!n?.graph && root(n.graph) === root(app.graph);
};

/** node -> off mode, for every node a bypasser keeps off. One that is off itself only counts when it wakes too. */
function heldOff(members) {
  const held = new Map();
  for (const set of holderSets) {
    for (const n of set) {
      if (!onScreen(n) || typeof n.holds !== "function") continue;
      if ((n.mode === 2 || n.mode === 4) && !members.includes(n)) continue;
      try {
        for (const [target, mode] of n.holds()) held.set(target, mode);
      } catch (_) {}
    }
  }
  return held;
}

// live Groups Bypassers, so the timers cost nothing in a workflow without one
const live = new Set();

// what the node shows (sockets, rows, size): stabilize redraws only when this changed
function faceSignature(node) {
  const ins = (node.inputs || []).map((i) => (i ? `${i.name}|${i.type}|${i.link}` : "")).join(",");
  const ws = (node.widgets || []).map((w) => (w ? `${w.name}|${w.label}|${w.value}|${w.disabled}` : "")).join(",");
  return `${ins};${ws};${node.size?.[0]}x${node.size?.[1]}`;
}

function normalizeColor(c) {
  if (!c) return "";
  c = String(c).trim().toLowerCase().replace("#", "");
  if (c.length === 3) c = c.replace(/(.)(.)(.)/, "$1$1$2$2$3$3");
  return c;
}

app.registerExtension({
  name: "LC123.GroupsBypasser",

  registerCustomNodes() {
    class LCGroupsBypasser extends LGraphNode {
      constructor(title) {
        const t =
          typeof title === "string" && title.trim() && title !== "Unnamed"
            ? title
            : NODE_TYPE;
        super(t);
        this.isVirtualNode = true;
        this.serialize_widgets = true;
        this.properties = this.properties || {};
        if (this.properties.matchTitle === undefined)
          this.properties.matchTitle = "";
        if (this.properties.matchColors === undefined)
          this.properties.matchColors = "";
        if (this.properties.sort === undefined)
          this.properties.sort = "position";
        if (this.properties.toggleRestriction === undefined)
          this.properties.toggleRestriction = "default";
        try {
          this.addProperty(
            "toggleRestriction",
            this.properties.toggleRestriction || "default",
            "combo",
            { values: ["default", "max one", "always one"] }
          );
        } catch (_) {}

        this.addOutput("OPT_CONNECTION", "*");

        this.color = "#28281E";
        this.bgcolor = "#28281E";
        this.size = [270, 90];

        this._lcTimer = null;
        this._lcGroups = []; // parallel to widgets / inputs
        this.description = LCGroupsBypasser.desc || this.description;
      }

      onNodeCreated() {
        live.add(this);
        this.scheduleStabilize(40);
      }

      onConfigure() {
        live.add(this);
        this.scheduleStabilize(100);
        this.scheduleStabilize(400);
      }

      onAdded() {
        live.add(this);
        this.scheduleStabilize(40);
      }

      onRemoved() {
        const r = super.onRemoved?.(...arguments);
        live.delete(this);
        return r;
      }

      scheduleStabilize(ms = 20) {
        clearTimeout(this._lcTimer);
        this._lcTimer = setTimeout(() => {
          try {
            this.stabilize();
            this.applyModes(true); // structure may have changed: apply every driven row now
          } catch (e) {
            console.warn("[LC Groups Bypasser]", e);
          }
        }, ms);
      }

      /** Filtered / sorted groups (same idea as filled * targets in LC Bypasser) */
      listGroups() {
        let groups = collectGroups(app.graph);

        const titleFilter = (this.properties.matchTitle || "").trim();
        if (titleFilter) {
          try {
            const re = new RegExp(titleFilter, "i");
            groups = groups.filter((g) => re.test(g.title || ""));
          } catch (_) {
            const low = titleFilter.toLowerCase();
            groups = groups.filter((g) =>
              (g.title || "").toLowerCase().includes(low)
            );
          }
        }

        const colorFilter = (this.properties.matchColors || "")
          .split(",")
          .map(normalizeColor)
          .filter(Boolean);
        if (colorFilter.length) {
          groups = groups.filter((g) => {
            const gc = normalizeColor(g.color || g.bgcolor || "");
            return colorFilter.some((c) => gc.includes(c) || c.includes(gc));
          });
        }

        if ((this.properties.sort || "position") === "alphanumeric") {
          groups.sort((a, b) =>
            (a.title || "").localeCompare(b.title || "")
          );
        } else {
          groups.sort((a, b) => {
            const ba = groupBounds(a);
            const bb = groupBounds(b);
            if (ba.y !== bb.y) return ba.y - bb.y;
            return ba.x - bb.x;
          });
        }
        return groups;
      }

      /**
       * Stabilize structure — mirrors LC Bypasser.stabilize / syncWidgets.
       * Widgets get a FIXED index callback at creation time (never rebound).
       */
      stabilize() {
        const graph = this.graph ?? app.graph; // own graph: its links, also inside a subgraph
        const before = faceSignature(this);
        const groups = this.listGroups();
        this._lcGroups = groups;
        if (!this.properties) this.properties = {};
        if (!this.properties.lcBindings) this.properties.lcBindings = {};
        const bindings = this.properties.lcBindings;

        if (!this.inputs) this.inputs = [];
        if (!this.widgets) this.widgets = [];

        // Snapshot current slot → stable group id before rebuild
        const prevIds = (this._lcSlotIds || []).slice();
        for (let i = 0; i < prevIds.length; i++) {
          const id = prevIds[i];
          if (!id) continue;
          const origin = getLinkedOrigin(graph, this.inputs[i]);
          bindings[id] = {
            value:
              this.widgets[i] != null ? !!this.widgets[i].value : true,
            originId: origin?.id ?? null,
            originSlot: origin ? linkOf(graph, this.inputs[i].link)?.origin_slot ?? null : null,
          };
        }

        // ---- BOOLEAN inputs (one per group), in-place ----
        while (this.inputs.length > groups.length) {
          const idx = this.inputs.length - 1;
          if (this.inputs[idx]?.link != null && graph) {
            try {
              graph.removeLink(this.inputs[idx].link);
            } catch (_) {}
          }
          try {
            LGraphNode.prototype.removeInput.call(this, idx);
          } catch (_) {
            this.inputs.pop();
          }
        }
        while (this.inputs.length < groups.length) {
          const i = this.inputs.length;
          const title = groups[i].title || `Group ${i + 1}`;
          this.addInput(title, "BOOLEAN");
        }

        this._lcSlotIds = [];
        for (let i = 0; i < groups.length; i++) {
          const g = groups[i];
          const id = groupStableId(g);
          this._lcSlotIds[i] = id;
          const title = g.title || `Group ${i + 1}`;
          this.inputs[i].name = title;
          if (this.inputs[i].label != null && this.inputs[i].label !== title) this.inputs[i].label = title;
          this.inputs[i].type = "BOOLEAN";
        }

        // a wire belongs to its group, not to the slot number: after groups re-sort or a middle group is deleted,
        // unplug wires that now sit on another group's slot; the loop below plugs each back in from its group's binding
        for (let i = 0; i < groups.length; i++) {
          const inp = this.inputs[i];
          if (inp?.link != null && prevIds[i] && prevIds[i] !== this._lcSlotIds[i] && graph) {
            try {
              graph.removeLink(inp.link);
            } catch (_) {}
          }
        }

        // ---- Widgets ----
        while (this.widgets.length < groups.length) {
          const pair = this.widgets.length;
          this.addWidget(
            "toggle",
            `Enable ${pair + 1}`,
            true,
            (val) => this.onToggleWidget(pair, val),
            { on: "yes", off: "no" }
          );
        }
        while (this.widgets.length > groups.length) {
          dropLastWidget(this);
        }

        // Restore values / try to reattach boolean by origin node id
        for (let i = 0; i < groups.length; i++) {
          const w = this.widgets[i];
          const inp = this.inputs[i];
          const id = this._lcSlotIds[i];
          const title = groups[i].title || `Group ${i + 1}`;
          const saved = bindings[id] || {};

          setToggleTitle(w, `Enable ${title}`);

          // Reconnect boolean from saved origin if slot empty
          if (inp.link == null && saved.originId != null && graph) {
            const origin = graph.getNodeById?.(saved.originId);
            const savedSlot = saved.originSlot != null && origin?.outputs?.[saved.originSlot] ? saved.originSlot : -1;
            const outSlot = savedSlot >= 0 ? savedSlot : origin?.outputs?.findIndex(
              (o) =>
                o &&
                (o.type === "BOOLEAN" ||
                  o.type === "*" ||
                  o.type === "boolean")
            );
            if (origin && outSlot >= 0) {
              try {
                origin.connect(outSlot, this, i);
              } catch (_) {}
            }
          }

          const driven = inp?.link != null;
          if (driven) {
            const bv = resolveBoolean(graph, inp);
            if (bv !== null) w.value = bv;
            else if (saved.value != null) w.value = !!saved.value;
            setWidgetLocked(w, true);
          } else {
            if (saved.value != null) w.value = !!saved.value;
            setWidgetLocked(w, false);
          }

          // persist
          const origin = getLinkedOrigin(graph, inp);
          bindings[id] = {
            value: !!w.value,
            originId: origin?.id ?? null,
            originSlot: origin ? linkOf(graph, inp.link)?.origin_slot ?? null : null,
          };
        }

        const minH = 60 + Math.max(groups.length, 1) * 30;
        if (!this.size) this.size = [270, minH];
        if (this.size[1] < minH) this.size[1] = minH;

        // the 5 s refresh used to redraw every time; now only when a socket, row or the size changed
        if (faceSignature(this) !== before) this.setDirtyCanvas?.(true, true);
      }

      /**
       * Same contract as LC Bypasser.onToggleWidget:
       * only the clicked index is changed.
       */
      onToggleWidget(index, value) {
        const inp = this.inputs?.[index];
        if (inp?.link != null) return;
        if (this.widgets?.[index]?._lcLocked) return;

        const restriction = this.properties?.toggleRestriction || "default";

        if (value && String(restriction).includes("one")) {
          for (let i = 0; i < (this.widgets || []).length; i++) {
            if (i === index) continue;
            if (this.inputs?.[i]?.link != null) continue;
            if (this.widgets[i]?._lcLocked) continue;
            if (!this.widgets[i]?.value) continue;
            this.widgets[i].value = false;
            this.setGroupEnabled(i, false);
          }
        }

        if (!value && restriction === "always one") {
          const anyOn = (this.widgets || []).some((w, i) => {
            if (i === index) return false;
            if (this.inputs?.[i]?.link != null || w._lcLocked) return false;
            return !!w.value;
          });
          if (!anyOn) {
            if (this.widgets[index]) this.widgets[index].value = true;
            this.setGroupEnabled(index, true);
            return;
          }
        }

        if (this.widgets[index]) this.widgets[index].value = value;
        this.setGroupEnabled(index, value);
      }

      setGroupEnabled(index, enabled) {
        const group = this._lcGroups?.[index];
        if (!group) return;
        const members = nodesInGroup(group.graph ?? groupGraph.get(group) ?? app.graph, group, this); // the group's own graph (subgraphs too)
        const held = enabled ? heldOff(members) : null;
        for (const n of members) changeMode(n, enabled ? held.get(n) ?? MODE_ALWAYS : MODE_BYPASS);
      }

      /**
       * Driven rows only (BOOLEAN connected):
       *   read socket → apply mode → lock widget
       * Manual rows are applied exclusively in onToggleWidget (no 300ms rewrite
       * that was causing lag + visual coupling).
       */
      applyModes(force = false) {
        const graph = this.graph ?? app.graph;
        if (!graph) return;
        const now = Date.now();

        for (let i = 0; i < (this._lcGroups || []).length; i++) {
          const inp = this.inputs?.[i];
          const w = this.widgets?.[i];
          if (!w) continue;

          const driven = inp?.link != null;

          if (!driven) {
            w._lcApplied = null;
            if (w._lcLocked) setWidgetLocked(w, false);
            continue;
          }

          const bv = resolveBoolean(graph, inp);
          if (bv === null) continue;
          if (w.value !== bv) w.value = bv;
          // A new value (or a different group in this row) is applied at once. The same value is re-applied about
          // once a second, which re-checks group membership so a node dragged into the group is still caught.
          const group = this._lcGroups[i];
          const last = w._lcApplied;
          if (force || !last || last.group !== group || last.value !== bv || now - last.t >= 1000) {
            this.setGroupEnabled(i, bv);
            w._lcApplied = { group, value: bv, t: now };
          }
          setWidgetLocked(w, true);
        }
      }

      onConnectionsChange() {
        this.scheduleStabilize(15);
        this.scheduleStabilize(80);
      }

      onPropertyChanged() {
        this.scheduleStabilize(40);
      }



      getExtraMenuOptions(canvas, options) {
        options.push(
          {
            content: "Refresh groups",
            callback: () => this.scheduleStabilize(5),
          },
          {
            content: "Enable all",
            callback: () => {
              for (let i = 0; i < (this.widgets || []).length; i++) {
                if (this.widgets[i]._lcLocked) continue;
                if (this.inputs?.[i]?.link != null) continue;
                this.widgets[i].value = true;
                this.onToggleWidget(i, true);
              }
            },
          },
          {
            content: "Bypass all",
            callback: () => {
              for (let i = 0; i < (this.widgets || []).length; i++) {
                if (this.widgets[i]._lcLocked) continue;
                if (this.inputs?.[i]?.link != null) continue;
                this.widgets[i].value = false;
                this.onToggleWidget(i, false);
              }
            },
          },
          {
            content: "Toggle all",
            callback: () => {
              for (let i = 0; i < (this.widgets || []).length; i++) {
                if (this.widgets[i]._lcLocked) continue;
                if (this.inputs?.[i]?.link != null) continue;
                const v = !this.widgets[i].value;
                this.widgets[i].value = v;
                this.onToggleWidget(i, v);
              }
            },
          },
          null,
          {
            content:
              "Restriction: " +
              (this.properties.toggleRestriction || "default"),
            callback: () => {
              const order = ["default", "max one", "always one"];
              const cur = this.properties.toggleRestriction || "default";
              this.properties.toggleRestriction =
                order[(order.indexOf(cur) + 1) % order.length];
            },
          },
          {
            content: "Sort: " + (this.properties.sort || "position"),
            callback: () => {
              const order = ["position", "alphanumeric"];
              const cur = this.properties.sort || "position";
              this.properties.sort =
                order[(order.indexOf(cur) + 1) % order.length];
              this.scheduleStabilize(5);
            },
          }
        );
        return options;
      }
    }

    LCGroupsBypasser.title = NODE_TYPE;
    LCGroupsBypasser.type = NODE_TYPE;
    LCGroupsBypasser.category = "LC123/utils";
    LCGroupsBypasser.comfyClass = NODE_TYPE;
    LCGroupsBypasser.collapsable = true;
    LCGroupsBypasser.desc = `Bypass whole groups from one place.\n\n• Discovers groups on the graph (optional title/color filters in properties).\n• One toggle per group — yes = group active, no = all nodes in that group bypassed.\n• enable (BOOLEAN) under each group — when wired, drives that group; toggle shows 🔒.\n• Right-click: Enable all / Bypass all / Toggle all; Restriction; Sort (position | alphanumeric).\n• OPT_CONNECTION — link to LC Bypasser Panel for a widgets-only remote.\nFully collapsible.`;
    LCGroupsBypasser.description = LCGroupsBypasser.desc;

    LCGroupsBypasser["@matchTitle"] = { type: "string" };
    LCGroupsBypasser["@matchColors"] = { type: "string" };
    LCGroupsBypasser["@sort"] = {
      type: "combo",
      values: ["position", "alphanumeric"],
    };
    LCGroupsBypasser["@toggleRestriction"] = {
      type: "combo",
      values: ["default", "max one", "always one"],
    };

    LiteGraph.registerNodeType(NODE_TYPE, LCGroupsBypasser);
    console.log(`[LC123.GroupsBypasser] registered (LC Bypasser pattern)`);
  },

  async setup() {
    // the root and, when a subgraph is open, the one on screen
    const tickGraphs = () => {
      const out = [app.graph];
      if (app.canvas?.graph && app.canvas.graph !== app.graph) out.push(app.canvas.graph);
      return out;
    };

    // Same cadence as LC Bypasser — applyModes only, no structure rebuild
    setInterval(() => {
      if (!live.size) return;
      for (const graph of tickGraphs()) {
        if (!graph?._nodes) continue;
        for (const n of graph._nodes) {
          if (n.type !== NODE_TYPE) continue;
          if (n.mode === 2 || n.mode === 4) continue; // bypassed / muted itself: hands off
          try {
            n.applyModes?.();
          } catch (_) {}
        }
      }
    }, 300);

    // Occasional structure refresh for new groups (rare)
    setInterval(() => {
      if (!live.size) return;
      for (const graph of tickGraphs()) {
        if (!graph?._nodes) continue;
        for (const n of graph._nodes) {
          if (n.type !== NODE_TYPE) continue;
          try {
            n.stabilize?.();
          } catch (_) {}
        }
      }
    }, 5000);
  },
});

// shared with LC Easy Group Bypasser, LC Easy Bypasser and LC Bypasser / LC Mute
export { nodesInGroup, collectGroups, resolveBoolean, groupGraph, holderSets, heldOff, onScreen };
