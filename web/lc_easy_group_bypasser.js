/**
 * LC Easy Group Bypasser: one group, one toggle ("Enable <group>"). Pick the group from the right-click menu
 * (Group ▸ ...) or type its title in the node's properties. No = the group and everything inside is bypassed.
 * Stands down while it is bypassed or muted itself, so it can sit inside a group another switch turns off. A "no"
 * stays a no when that group comes back on.
 */
import { app } from "../../scripts/app.js";
import { nodesInGroup, collectGroups, resolveBoolean, groupGraph, holderSets, heldOff, onScreen } from "./lc_groups_bypasser.js";

const TYPE = "LC Easy Group Bypasser";
const ALWAYS = 0, NEVER = 2, BYPASS = 4;
const live = new Set();

const groupTitles = () => [...new Set(collectGroups(app.graph).map((g) => g?.title).filter(Boolean))];

app.registerExtension({
  name: "LC123.EasyGroupBypasser",

  registerCustomNodes() {
    class LCEasyGroupBypasser extends LGraphNode {
      constructor(title) {
        super(typeof title === "string" && title.trim() && title !== "Unnamed" ? title : TYPE);
        this.isVirtualNode = true;
        this.serialize_widgets = true;
        this.properties = this.properties || {};
        if (this.properties.group === undefined) this.properties.group = "";
        if (this.properties.offMode === undefined) this.properties.offMode = "bypass";
        this.addInput("enable", "BOOLEAN", { shape: 7 }); // optional: a switch drives the toggle (🔒)
        this.addWidget("toggle", "enabled", true, () => this.apply(true), { on: "yes", off: "no" });
        this.color = "#AF6419";
        this.bgcolor = "#AF6419";
        this.size = [300, 58];
        this._applied = null;
      }

      // Opening a file never wakes a node: only a "no" is applied then. (The section of a "yes" node may be off.)
      configure(info) {
        this._loading = true;
        try { return super.configure(info); } finally { setTimeout(() => { this._loading = false; }, 0); }
      }

      keepOff() { if (this.toggle()?.value === false) this.apply(true); }

      onAdded() { live.add(this); this.refreshLabel(); }
      onConfigure() { live.add(this); setTimeout(() => { this.refreshLabel(); this.keepOff(); }, 400); }
      onRemoved() { live.delete(this); }
      onPropertyChanged(name, value) {
        if (this._loading) return;
        if (name === "group") this.autoTitle(value);
        if (name === "group" || name === "offMode") setTimeout(() => { this.refreshLabel(); this.apply(true); }, 0);
      }

      // picking a group names the node "<group> Bypasser", unless the user gave it a title of their own
      autoTitle(group) {
        const g = String(group || "").trim();
        if (!g) return;
        const cur = String(this.title || "").trim();
        if (cur && cur !== TYPE && cur !== this.properties.autoTitle) return;
        this.title = `${g} Bypasser`;
        this.properties.autoTitle = this.title;
        this.setDirtyCanvas?.(true, true);
      }

      toggle() { return this.widgets?.find((w) => w.name === "enabled"); }

      refreshLabel() {
        const w = this.toggle();
        if (!w) return;
        const g = String(this.properties.group || "");
        const locked = this.inputs?.[0]?.link != null;
        let text = !g ? "Enable (right-click: pick a group)" : groupTitles().includes(g) ? `Enable ${g}` : `⚠ Enable ${g} (not found)`;
        if (locked) text = "🔒 " + text;
        if (w.label !== text) { w.label = text; this.setDirtyCanvas?.(true, true); }
        w.disabled = locked;
      }

      members() {
        const title = String(this.properties.group || "");
        if (!title) return [];
        return collectGroups(app.graph).filter((g) => g?.title === title)
          .flatMap((g) => nodesInGroup(g.graph ?? groupGraph.get(g) ?? app.graph, g, this));
      }

      /** The nodes this keeps off: an outer section switched on leaves them off */
      holds() {
        if (this.toggle()?.value !== false) return [];
        const mode = this.properties.offMode === "mute" ? NEVER : BYPASS;
        return this.members().map((n) => [n, mode]);
      }

      apply(force = false) {
        if (!onScreen(this)) return; // another tab's workflow: a group there can have the same title
        if (this.mode === NEVER || this.mode === BYPASS) { this._wasOff = true; return; } // off itself: hands off
        const woke = this._wasOff;
        this._wasOff = false;
        const w = this.toggle();
        const title = String(this.properties.group || "");
        if (!w || !title) return;
        const inp = this.inputs?.[0];
        const driven = inp?.link != null;
        if (driven) {
          const bv = resolveBoolean(this.graph ?? app.graph, inp);
          if (bv !== null && w.value !== bv) w.value = bv;
        }
        const mode = w.value ? ALWAYS : this.properties.offMode === "mute" ? NEVER : BYPASS;
        const now = Date.now(), last = this._applied;
        // a click applies at once; a wired switch on change, and re-checks membership about once a second
        // a "no" is applied again when this wakes up
        if (!force && !(woke && !w.value) && !(driven && (!last || last.mode !== mode || last.group !== title || now - last.t >= 1000))) return;
        const members = this.members();
        const held = mode === ALWAYS ? heldOff(members) : null;
        for (const n of members) {
          const m = held?.get(n) ?? mode;
          if (n.mode !== m) { n.mode = m; n.setDirtyCanvas?.(true, true); }
        }
        this._applied = { mode, group: title, t: now };
        app.graph?.setDirtyCanvas?.(true, true);
      }

      onConnectionsChange() {
        const loading = this._loading || app.configuringGraph;
        setTimeout(() => { this.refreshLabel(); loading ? this.keepOff() : this.apply(true); }, 20);
      }

      getExtraMenuOptions(canvas, options) {
        const pick = (t) => { this.properties.group = t; this.autoTitle(t); this.refreshLabel(); this.apply(true); };
        options.unshift(
          {
            content: "Group",
            has_submenu: true,
            submenu: { options: groupTitles().map((t) => ({ content: t, callback: () => pick(t) })) },
          },
          { content: `When off: ${this.properties.offMode === "mute" ? "mute" : "bypass"}`,
            callback: () => { this.properties.offMode = this.properties.offMode === "mute" ? "bypass" : "mute"; this.apply(true); } },
          null,
        );
        return options;
      }
    }

    LCEasyGroupBypasser.title = TYPE;
    LCEasyGroupBypasser.type = TYPE;
    LCEasyGroupBypasser.category = "LC123/utils";
    LCEasyGroupBypasser.comfyClass = TYPE;
    LCEasyGroupBypasser.collapsable = true;
    LCEasyGroupBypasser["@offMode"] = { type: "combo", values: ["bypass", "mute"] };
    LCEasyGroupBypasser.desc = "One group, one toggle.\n\n• Right-click > Group: pick the group (or type its title in the properties). The node renames itself \"<group> Bypasser\" unless you gave it your own title.\n• No = the group and everything in it is bypassed (right-click > When off: mute instead).\n• enable (BOOLEAN, optional): wire a switch to drive it (🔒).\n• Stands down while it is bypassed itself, so it can sit inside a group another switch turns off.";
    LCEasyGroupBypasser.description = LCEasyGroupBypasser.desc;
    LiteGraph.registerNodeType(TYPE, LCEasyGroupBypasser);
  },

  async setup() {
    holderSets.push(live);
    setInterval(() => {
      if (!live.size) return;
      for (const n of live) {
        if (!n.graph) { live.delete(n); continue; }
        try { n.refreshLabel(); n.apply(); } catch (_) {}
      }
    }, 300);
  },
});
