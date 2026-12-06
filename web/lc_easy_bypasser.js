/**
 * LC Easy Bypasser: one node, one toggle ("Enable <node>"). Wire any output of the node to the single socket; the
 * bypasser names itself "<node> Bypasser" and follows the node's title. No = that node is bypassed (right-click
 * When off: mute instead). Stands down while it is bypassed or muted itself, so it can sit inside a group another
 * switch turns off.
 */
import { app } from "../../scripts/app.js";

const TYPE = "LC Easy Bypasser";
const ALWAYS = 0, NEVER = 2, BYPASS = 4;
const live = new Set();

app.registerExtension({
  name: "LC123.EasyBypasser",

  registerCustomNodes() {
    class LCEasyBypasser extends LGraphNode {
      constructor(title) {
        super(typeof title === "string" && title.trim() && title !== "Unnamed" ? title : TYPE);
        this.isVirtualNode = true;
        this.serialize_widgets = true;
        this.properties = this.properties || {};
        if (this.properties.offMode === undefined) this.properties.offMode = "bypass";
        this.addInput("node", "*");
        this.addWidget("toggle", "enabled", true, () => this.apply(true), { on: "yes", off: "no" });
        this.color = "#AF6419";
        this.bgcolor = "#AF6419";
        this.size = [300, 58];
        this._applied = null;
      }

      onAdded() { live.add(this); this.refreshLabel(); }
      onConfigure() { live.add(this); setTimeout(() => { this.refreshLabel(); this.apply(true); }, 400); }
      onRemoved() { live.delete(this); }
      onPropertyChanged(name) { if (name === "offMode") setTimeout(() => this.apply(true), 0); }

      target() {
        const inp = this.inputs?.[0];
        if (inp?.link == null) return null;
        const g = this.graph ?? app.graph;
        const l = g?.links?.[inp.link] ?? g?.links?.get?.(inp.link);
        return l ? g.getNodeById?.(l.origin_id) ?? null : null;
      }

      targetName() {
        const t = this.target();
        return t ? String(t.title || t.type || "").trim() : "";
      }

      // a wired node names the bypasser "<node> Bypasser" and follows renames, unless the user gave it a title of their own
      autoTitle(name) {
        if (!name) return;
        const cur = String(this.title || "").trim();
        if (cur && cur !== TYPE && cur !== this.properties.autoTitle) return;
        const t = `${name} Bypasser`;
        if (cur === t) return;
        this.title = t;
        this.properties.autoTitle = t;
        this.setDirtyCanvas?.(true, true);
      }

      toggle() { return this.widgets?.find((w) => w.name === "enabled"); }

      refreshLabel() {
        const w = this.toggle();
        if (!w) return;
        const name = this.targetName();
        this.autoTitle(name);
        const text = name ? `Enable ${name}` : "Enable (wire a node to the socket)";
        if (w.label !== text) { w.label = text; this.setDirtyCanvas?.(true, true); }
      }

      apply(force = false) {
        if (this.mode === NEVER || this.mode === BYPASS) return; // off itself: hands off
        const w = this.toggle();
        const t = this.target();
        if (!w || !t) return;
        const mode = w.value ? ALWAYS : this.properties.offMode === "mute" ? NEVER : BYPASS;
        if (!force) return; // a click applies at once
        if (t.mode !== mode) { t.mode = mode; t.setDirtyCanvas?.(true, true); }
        this._applied = { mode, id: t.id };
        app.graph?.setDirtyCanvas?.(true, true);
      }

      onConnectionsChange() { setTimeout(() => { this.refreshLabel(); this.apply(true); }, 20); }

      getExtraMenuOptions(canvas, options) {
        options.unshift(
          { content: `When off: ${this.properties.offMode === "mute" ? "mute" : "bypass"}`,
            callback: () => { this.properties.offMode = this.properties.offMode === "mute" ? "bypass" : "mute"; this.apply(true); } },
          null,
        );
        return options;
      }
    }

    LCEasyBypasser.title = TYPE;
    LCEasyBypasser.type = TYPE;
    LCEasyBypasser.category = "LC123/utils";
    LCEasyBypasser.comfyClass = TYPE;
    LCEasyBypasser.collapsable = true;
    LCEasyBypasser["@offMode"] = { type: "combo", values: ["bypass", "mute"] };
    LCEasyBypasser.desc = "One node, one toggle.\n\n• Wire any output of the node to the socket. The bypasser renames itself \"<node> Bypasser\" and follows the node's title, unless you gave it your own title.\n• No = that node is bypassed (right-click > When off: mute instead).\n• Stands down while it is bypassed itself, so it can sit inside a group another switch turns off.";
    LCEasyBypasser.description = LCEasyBypasser.desc;
    LiteGraph.registerNodeType(TYPE, LCEasyBypasser);
  },

  async setup() {
    setInterval(() => {
      if (!live.size) return;
      for (const n of live) {
        if (!n.graph) { live.delete(n); continue; }
        try { n.refreshLabel(); n.apply(); } catch (_) {}
      }
    }, 300);
  },
});
