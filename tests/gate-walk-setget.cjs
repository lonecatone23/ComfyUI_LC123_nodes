// Run with node tests/gate-walk-setget.cjs [path/to/lc_batch_gate.js] [--before].
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const file = process.argv[2] || path.join(__dirname, "../web/lc_batch_gate.js");
const context = vm.createContext({ app: { registerExtension() {} }, api: {} });
vm.runInContext(fs.readFileSync(file, "utf8").replace(/^import .*;\r?\n/gm, "") +
  "\nthis.walks = { idsAbove, batchGatesAbove, moved, changedSince, patchPrompt, pending };", context);
const { idsAbove, batchGatesAbove, moved, changedSince } = context.walks;
function graph(map = false) {
  return { _nodes: [], links: map ? new Map() : {},
    getNodeById(id) { return this._nodes.find(n => n.id === id); } };
}
function node(g, id, type, name) {
  const n = { graph: g, id, type, inputs: [], widgets: name ? [{ name: "name", value: name }] : [] };
  g._nodes.push(n);
  return n;
}
let nextLink = 1;
function wire(src, dst, name = "input") {
  const id = nextLink++;
  const link = { origin_id: src.id };
  if (dst.graph.links instanceof Map) dst.graph.links.set(id, link);
  else dst.graph.links[id] = link;
  dst.inputs.push({ name, link: id });
}
function chain(map = false) {
  const g = graph(map);
  const gate = node(g, 1, "LCPreviewGate");
  const get = node(g, 2, "GetNode", "x");
  const set = node(g, 3, "SetNode", "x");
  const a = node(g, 4, "A");
  const batch = node(g, 5, "LCBatchGate");
  const b = node(g, 6, "B");
  wire(get, gate); wire(a, set); wire(batch, a); wire(b, batch);
  return { g, gate, get, set, a, batch, b };
}
const ids = n => [...idsAbove(n)].sort();
const batches = n => Array.from(batchGatesAbove(n), x => x.id);
if (process.argv.includes("--before")) {
  const { gate } = chain();
  assert.deepEqual(ids(gate), ["2"]);
  assert.deepEqual(batches(gate), []);
  console.log("Before: idsAbove = [Get(2)]; batchGatesAbove = []; walk stops at Get.");
  process.exit(0);
}
for (const map of [false, true]) {
  const { g, gate, get, set, a, batch, b } = chain(map);
  context.app.graph = g;
  assert.deepEqual(ids(gate), ["4", "5", "6"]);
  assert.deepEqual(batches(gate), [5]);
  assert.equal(changedSince({ 4: { class_type: "A", inputs: { value: 1 } } },
    { 4: { class_type: "A", inputs: { value: 2 } } }, idsAbove(gate)), true);
  let calls = 0;
  get.findSetter = scope => { assert.equal(scope, g); calls++; return set; };
  assert.deepEqual(ids(gate), ["4", "5", "6"]);
  assert.ok(calls);
  // Nested Set/Get, then a virtual-only cycle and a missing setter.
  const get2 = node(g, 7, "GetNode", "y");
  const set2 = node(g, 8, "SetNode", "y");
  set.inputs = []; wire(get2, set); wire(a, set2);
  assert.deepEqual(ids(gate), ["4", "5", "6"]);
  set2.inputs = []; wire(get, set2);
  assert.deepEqual(ids(gate), []);
  delete get.findSetter; get.widgets[0].value = "missing";
  assert.deepEqual(ids(gate), []);
  // Direct wires and the next Preview Gate boundary retain their behavior.
  gate.inputs = []; wire(a, gate);
  b.type = "LCPreviewGate";
  const other = node(g, 9, "LCBatchGate"); wire(other, b);
  assert.deepEqual(batches(gate), [5]);
  assert.deepEqual(ids(gate), ["4", "5", "6", "9"]);
  wire(a, other); // real-node cycle
  assert.deepEqual(ids(gate), ["4", "5", "6", "9"]);
  console.log(`After (${map ? "Map" : "object"} links): reaches A(4), BatchGate(5), B(6); virtual ids excluded; changes detected; lookup, chains, missing setters, cycles and preview boundary pass.`);
}
// The method may return a setter in an ancestor graph. Link ids deliberately collide.
{
  const { g: parent, gate, set } = chain(true);
  const child = graph(true);
  const get = node(child, 2, "GetNode", "x");
  const innerGate = node(child, 1, "LCPreviewGate");
  wire(get, innerGate);
  get.findSetter = scope => { assert.equal(scope, child); return set; };
  assert.deepEqual(ids(innerGate), ids(gate));
  assert.deepEqual(batches(innerGate), [5]);
  console.log("After: ancestor setter uses its own graph for links.");
}
{
  const g = graph();
  const consumer = node(g, 1, "Consumer");
  const get = node(g, 2, "GetNode", "seed");
  const set = node(g, 3, "SetNode", "seed");
  const primitive = node(g, 4, "PrimitiveNode");
  primitive.widgets = [{ name: "value", value: 1 }, { name: "control_after_generate", value: "increment" }];
  wire(get, consumer, "seed"); wire(primitive, set);
  assert.equal(moved(consumer, "seed"), true);
  primitive.widgets[1].value = "fixed";
  assert.equal(moved(consumer, "seed"), false);
  primitive.widgets = [{ name: "value", value: 1 }];
  wire(get, primitive, "value");
  assert.equal(moved(consumer, "seed"), false);
  console.log("After: moved follows Set/Get to Primitive controls and terminates on cycles.");
}

{
  const { g, gate } = chain();
  context.app.graph = g;
  context.console = { log() {} };
  context.walks.pending.set("1", { owner: [0, 1], dropped: new Set([1]) });
  const output = { 1: { inputs: {} }, 5: { inputs: {} } };
  context.walks.patchPrompt(output);
  assert.equal(output[1].inputs.phase, "all:stored");
  assert.equal(output[1].inputs.drop, "1");
  assert.equal(output[5].inputs.phase, "all:1");
  assert.equal(output[5].inputs.drop, "1");
  console.log("After: patchPrompt sets Preview/Batch Gate phase and drop through Set/Get.");
}
