import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { ComfyWidgets } from "../../scripts/widgets.js";
import { CapTimelineEditorApp } from "./CapTimelineEditorApp.js";
import { isEditingField } from "./timeline/utils.js";

const NODE_CLASS = "CAP_TimelineEditor";
const SCALAR_WIDGETS = ["fps", "width", "height"];
const OBSOLETE_WIDGETS = ["ignore_occluded", "assets_dir", "global_prompt"];
const LEGACY_PROMPT_FIELDS = [
    "global_prompt", "style_prompt", "non_diegetic_music", "negative_prompt",
    "prefix_prompt", "prompt_prefix", "suffix_prompt", "prompt_suffix",
];

function migrateTimelineOutputs(graph) {
    if (!graph) return;
    const removedSlots = new Map();
    const removedLinks = new Set();
    for (const node of graph.nodes || []) {
        if (node.type !== NODE_CLASS) continue;
        const slot = node.outputs?.findIndex(output => output.name === "prepend_prompt") ?? -1;
        if (slot < 0) continue;
        removedSlots.set(String(node.id), slot);
        for (const id of node.outputs[slot].links || []) removedLinks.add(id);
        node.outputs.splice(slot, 1);
        node.outputs.forEach((output, index) => {
            if (output.slot_index != null) output.slot_index = index;
        });
    }
    if (removedSlots.size) {
        graph.links = (graph.links || []).filter(link => {
            const array = Array.isArray(link);
            const id = array ? link[0] : link.id;
            const origin = array ? link[1] : link.origin_id;
            const slot = array ? link[2] : link.origin_slot;
            const removed = removedSlots.get(String(origin));
            if (removed !== undefined && slot === removed) removedLinks.add(id);
            if (removedLinks.has(id)) return false;
            if (removed !== undefined && slot > removed) {
                if (array) link[2]--;
                else link.origin_slot--;
            }
            return true;
        });
        for (const node of graph.nodes || []) {
            for (const input of node.inputs || []) {
                if (removedLinks.has(input.link)) input.link = null;
            }
        }
        // Subgraph boundary ports also retain link IDs.
        for (const output of graph.outputs || []) {
            if (output.linkIds) output.linkIds = output.linkIds.filter(id => !removedLinks.has(id));
        }
    }
    for (const subgraph of graph.definitions?.subgraphs || []) migrateTimelineOutputs(subgraph);
}

function configuredNamedValues(info) {
    const named = { ...(info?.properties?.cat_named || {}) };
    const inputs = Array.isArray(info?.inputs) ? info.inputs : [];
    const values = Array.isArray(info?.widgets_values) ? info.widgets_values : [];
    for (const key of ["project_json", "storyboard_json", "prompt_history_json", ...LEGACY_PROMPT_FIELDS]) {
        if (named[key] != null) continue;
        const index = inputs.findIndex((row) => row?.name === key && row?.widget);
        if (index >= 0 && values[index] != null) named[key] = values[index];
    }
    // Older workflows have no storyboard slot; positional restoration may fill
    // the new widget with an unrelated legacy scalar.
    if (named.storyboard_json == null && !inputs.some(row => row?.name === "storyboard_json")) {
        named.storyboard_json = "";
    }
    if (named.prompt_history_json == null && !inputs.some(row => row?.name === "prompt_history_json")) named.prompt_history_json = "";
    return named;
}

function preserveLegacyPromptFields(node, named = null) {
    const values = {};
    for (const key of LEGACY_PROMPT_FIELDS) {
        const widget = node.widgets?.find((row) => row.name === key);
        const value = named?.[key] ?? widget?.value;
        if (String(value || "").trim()) values[key] = String(value);
        const prefixKey = `${key}_prefix_line`;
        const prefix = named?.[prefixKey];
        if (String(prefix || "").trim()) values[prefixKey] = String(prefix);
    }
    if (!Object.keys(values).length) return;
    const projectWidget = node.widgets?.find((row) => row.name === "project_json");
    const raw = named?.project_json ?? projectWidget?.value;
    let project;
    try {
        project = raw && typeof raw === "object" ? JSON.parse(JSON.stringify(raw)) : JSON.parse(String(raw || ""));
    } catch {
        return;
    }
    if (!project || typeof project !== "object" || Array.isArray(project)) return;
    for (const [key, value] of Object.entries(values)) {
        const current = String(project[key] || "").trim();
        project[key] = current && current !== value.trim() ? `${current}\n\n${value}` : value;
    }
    if (projectWidget) projectWidget.value = JSON.stringify(project);
}

function flushOpenTimelineEditors() {
    const graph = app.rootGraph ?? app.graph;
    CapTimelineEditorApp.flushOpenEditors(graph);
    for (const node of graph?._nodes ?? []) {
        if (node.comfyClass === NODE_CLASS && node._teApp?._timeline) {
            try { node._teApp._saveToWidgets(); } catch { /* ignore */ }
        }
    }
}

function hookQueuePrompt() {
    const wrap = (target, key) => {
        if (!target || typeof target[key] !== "function" || target[key]._capTeHooked) return;
        const orig = target[key];
        target[key] = async function (...args) {
            flushOpenTimelineEditors();
            for (const node of app.graph?._nodes || []) {
                if (node.comfyClass === NODE_CLASS) await ensureTimelineApp(node)._ensureProjectIdentityForWidgets();
            }
            return orig.apply(this, args);
        };
        target[key]._capTeHooked = true;
    };
    wrap(app, "queuePrompt");
    wrap(api, "queuePrompt");
}

/** Flush open editors into widgets before ComfyUI serializes the graph
 * (workflow tab switch persists the draft via serialize). */
function hookGraphSerialize() {
    const proto = app.graph?.constructor?.prototype;
    if (!proto || typeof proto.serialize !== "function" || proto.serialize._capTeHooked) return;
    const orig = proto.serialize;
    proto.serialize = function (...args) {
        CapTimelineEditorApp.flushOpenEditors(this);
        return orig.apply(this, args);
    };
    proto.serialize._capTeHooked = true;
}

/** Close fullscreen UI before nodes are torn down on graph.clear(). */
function hookGraphClear() {
    const proto = app.graph?.constructor?.prototype;
    if (!proto || typeof proto.clear !== "function" || proto.clear._capTeHooked) return;
    const orig = proto.clear;
    proto.clear = function (...args) {
        CapTimelineEditorApp.flushOpenEditors(this);
        CapTimelineEditorApp.forceCloseAll();
        return orig.apply(this, args);
    };
    proto.clear._capTeHooked = true;
}

/**
 * Flush timeline widgets BEFORE loadGraphData's beforeLoadNewGraph capture,
 * so the leaving tab's draft includes the latest project_json.
 * When returning to a tab, prefer the frozen snapshot taken on deactivate so a
 * corrupted in-memory activeState cannot wipe nodes / AI prompts.
 */
function hookLoadGraphData() {
    if (typeof app.loadGraphData !== "function" || app.loadGraphData._capTeHooked) return;
    const orig = app.loadGraphData;
    app.loadGraphData = async function (graphData, ...rest) {
        try {
            CapTimelineEditorApp.flushOpenEditors(app.rootGraph ?? app.graph);
        } catch { /* ignore */ }

        // loadGraphData(data, clean?, restore?, workflow?, options?)
        const workflow = rest.length >= 3 ? rest[2] : null;
        const frozen = workflow?._capTeFrozenActiveState
            ?? workflow?.changeTracker?._capTeFrozenActiveState
            ?? null;
        const data = frozen || graphData;
        migrateTimelineOutputs(data);
        if (frozen && workflow?.changeTracker) {
            try { workflow.changeTracker.activeState = frozen; } catch { /* ignore */ }
        }
        return orig.call(this, data, ...rest);
    };
    app.loadGraphData._capTeHooked = true;
}

function _capTeCloneGraphState(state) {
    if (!state) return null;
    try { return JSON.parse(JSON.stringify(state)); } catch { return null; }
}

function _capTeResolveChangeTrackerClass() {
    const fromApi = globalThis.comfyAPI?.changeTracker?.ChangeTracker;
    if (fromApi?.prototype?.deactivate) return fromApi;
    // Fallback once any workflow tracker exists (comfyAPI may boot late).
    try {
        const proto = Object.getPrototypeOf(
            globalThis.comfyAPI?.workflowService?.()?.activeWorkflow?.changeTracker ?? {},
        );
        if (proto?.deactivate) return proto.constructor;
    } catch { /* ignore */ }
    return null;
}

/**
 * ComfyUI ChangeTracker.squashState is debounced 50ms after deactivate/capture.
 * On tab switch the old workflow stays "active" briefly while rootGraph already
 * shows the new workflow — squash then overwrites the old tab's activeState with
 * the new graph. Coming back loads that corrupted activeState → nodes / AI prompts
 * look "reset". Both tabs having Timeline Editor makes the race easy to hit.
 */
function _capTeFullscreenOpen() {
    const te = CapTimelineEditorApp._open;
    return !!(te && !te._destroyed && te._overlay?.classList.contains("open"));
}

/**
 * ChangeTracker.init binds window keydown (capture) and defers Ctrl+Z to rAF.
 * stopImmediatePropagation on our handler cannot cancel that already-queued
 * undo — which restores the graph and closes the timeline editor. Block
 * tracker undo/redo while the fullscreen shell is open.
 */
function _capTePatchChangeTrackerUndo() {
    const CT = _capTeResolveChangeTrackerClass();
    if (!CT?.prototype || CT.prototype.undoRedo?._capTeUndoPatched) {
        return !!CT?.prototype?.undoRedo?._capTeUndoPatched;
    }
    const origUndoRedo = CT.prototype.undoRedo;
    CT.prototype.undoRedo = async function (e) {
        if (_capTeFullscreenOpen()) return true;
        return origUndoRedo.apply(this, arguments);
    };
    CT.prototype.undoRedo._capTeUndoPatched = true;

    if (typeof CT.prototype.undo === "function") {
        const origUndo = CT.prototype.undo;
        CT.prototype.undo = async function (...args) {
            if (_capTeFullscreenOpen()) return;
            return origUndo.apply(this, args);
        };
    }
    if (typeof CT.prototype.redo === "function") {
        const origRedo = CT.prototype.redo;
        CT.prototype.redo = async function (...args) {
            if (_capTeFullscreenOpen()) return;
            return origRedo.apply(this, args);
        };
    }
    return true;
}

function patchChangeTrackerAgainstTabRace() {
    const CT = _capTeResolveChangeTrackerClass();
    _capTePatchChangeTrackerUndo();
    if (!CT?.prototype || CT.prototype.deactivate?._capTePatched) return !!CT?.prototype?.deactivate?._capTePatched;

    const origCapture = CT.prototype.captureCanvasState;
    CT.prototype.captureCanvasState = function (...args) {
        if (this._capTeInactive) return;
        return origCapture.apply(this, args);
    };

    const reviveSquash = (tracker) => {
        tracker._capTeInactive = false;
        if (tracker._capTeSquashStubbed && tracker._capTeSquashOrig) {
            tracker.squashState = tracker._capTeSquashOrig;
            tracker._capTeSquashStubbed = false;
            tracker._capTeSquashOrig = null;
        }
    };

    const freezeActiveState = (tracker) => {
        const frozen = _capTeCloneGraphState(tracker.activeState);
        if (!frozen) return;
        tracker.activeState = frozen;
        tracker._capTeFrozenActiveState = frozen;
        if (tracker.workflow) tracker.workflow._capTeFrozenActiveState = frozen;
    };

    const stubSquash = (tracker) => {
        try { tracker.squashState?.cancel?.(); } catch { /* ignore */ }
        if (typeof tracker.squashState !== "function" || tracker._capTeSquashStubbed) return;
        tracker._capTeSquashOrig = tracker.squashState;
        const stub = () => {};
        stub.cancel = () => {
            try { tracker._capTeSquashOrig?.cancel?.(); } catch { /* ignore */ }
        };
        stub.flush = () => {};
        tracker.squashState = stub;
        tracker._capTeSquashStubbed = true;
    };

    const origDeactivate = CT.prototype.deactivate;
    CT.prototype.deactivate = function (...args) {
        // Already left this tab — do not re-capture from a canvas that may now
        // belong to another workflow.
        if (this._capTeInactive && this._capTeFrozenActiveState) {
            stubSquash(this);
            return;
        }
        // Force capture even if a drag/gesture left changeCount > 0 (otherwise
        // deactivate silently keeps a stale activeState and coming back loses edits).
        this.changeCount = 0;
        this._capTeInactive = false;
        try {
            CapTimelineEditorApp.flushOpenEditors(app.rootGraph ?? app.graph);
        } catch { /* ignore */ }
        let ret;
        try {
            ret = origDeactivate.apply(this, args);
        } finally {
            this.changeCount = 0;
        }
        stubSquash(this);
        freezeActiveState(this);
        this._capTeInactive = true;
        return ret;
    };
    CT.prototype.deactivate._capTePatched = true;

    const origRestore = CT.prototype.restore;
    CT.prototype.restore = function (...args) {
        reviveSquash(this);
        return origRestore.apply(this, args);
    };

    const origReset = CT.prototype.reset;
    CT.prototype.reset = function (...args) {
        reviveSquash(this);
        const ret = origReset.apply(this, args);
        // Loaded graph is now authoritative — refresh freeze baseline.
        freezeActiveState(this);
        return ret;
    };

    return true;
}

function swapWhWidgets(node) {
    const widthW = node.widgets?.find(w => w.name === "width");
    const heightW = node.widgets?.find(w => w.name === "height");
    if (!widthW || !heightW) return;
    const prevW = widthW.value;
    widthW.value = heightW.value;
    heightW.value = prevW;
    node._teApp?._syncScalarsToProjectJson?.();
    node._teApp?._scheduleProgramPreview?.();
    node.setDirtyCanvas?.(true, true);
}

function hookSwapWhWidget(node) {
    const w = node.widgets?.find(widget => widget.name === "swap_wh");
    if (!w || w._capSwapWhHooked) return;
    w._capSwapWhHooked = true;
    const orig = w.callback;
    w.callback = function (...args) {
        const ret = orig?.apply(this, args);
        // Toggle only: exchange current width/height (do not force presets).
        swapWhWidgets(node);
        return ret;
    };
}

function hookScalarWidgets(node) {
    for (const name of SCALAR_WIDGETS) {
        const w = node.widgets?.find(widget => widget.name === name);
        if (!w || w._capScalarHooked) continue;
        w._capScalarHooked = true;
        const orig = w.callback;
        w.callback = function (...args) {
            const ret = orig?.apply(this, args);
            node._teApp?._syncScalarsToProjectJson?.();
            node._teApp?._syncProjectScalarDisplay?.();
            return ret;
        };
    }
    hookSwapWhWidget(node);
}

function onTeGlobalKeyDown(e) {
    const te = CapTimelineEditorApp._open;
    if (!te) return;
    // The IME owns its candidate keys. Alt+wheel should only refocus the timeline outside fields.
    if ((e.key === "Alt" || e.isComposing || e.keyCode === 229) && isEditingField(e)) return;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey
        && (["KeyC", "KeyV", "KeyX"].includes(e.code) || ["c", "v", "x"].includes(e.key?.toLowerCase()))
        && (isEditingField(e) || ((e.code === "KeyC" || e.key?.toLowerCase() === "c") && window.getSelection()?.toString()))) {
        e.stopPropagation();
        e.stopImmediatePropagation();
        return;
    }
    if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && isEditingField(e)) {
        // Keep native caret movement; neither timeline nor graph shortcuts own these keys.
        e.stopImmediatePropagation();
        return;
    }
    if (e.key === "Alt") {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
        te._overlay?.focus?.({ preventScroll: true });
        return;
    }
    if (te.handleModalKey(e)) return;
    // Gen-edit modal owns Space / timeline keys — beat both Timeline instances.
    if (te.handleGenEditKey?.(e)) return;
    // Undo/redo first — must beat ComfyUI's capture-phase graph undo.
    if (te.handleShortcutKey(e)) return;
    if (te.handleMediaPreviewKey(e)) return;
    if (te.handleAiOptimizeKey(e)) return;
    if (te.handleDeleteKey(e)) return;
}

function onTeGlobalPaste(e) {
    if (!CapTimelineEditorApp._open) return;
    const editor = e.composedPath?.().find(node => node?.localName === "cap-inline-prompt");
    if (editor) editor.paste(e);
}

function onTeGlobalKeyUp(e) {
    const te = CapTimelineEditorApp._open;
    if (!te || e.key !== "Alt" || isEditingField(e)) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation?.();
    te._overlay?.focus?.({ preventScroll: true });
}

function removeObsoleteWidgets(node) {
    if (!node.widgets?.length) return;
    for (let i = node.widgets.length - 1; i >= 0; i--) {
        if (OBSOLETE_WIDGETS.includes(node.widgets[i]?.name)) {
            node.widgets.splice(i, 1);
        }
    }
}

function markNoSerialize(node, named = null) {
    preserveLegacyPromptFields(node, named);
    removeObsoleteWidgets(node);
    if (!node.widgets?.some(w => w.name === "prompt_history_json")) {
        const { widget } = ComfyWidgets.STRING(node, "prompt_history_json", ["STRING", { default: "", multiline: true }], app);
        widget.value = named?.prompt_history_json ?? node.properties?.cat_named?.prompt_history_json ?? "";
    }
    if (!node.widgets?.some(w => w.name === "storyboard_json")) {
        const { widget } = ComfyWidgets.STRING(node, "storyboard_json", ["STRING", { default: "", multiline: true }], app);
        widget.value = named?.storyboard_json ?? node.properties?.cat_named?.storyboard_json ?? "";
    }
    for (const w of node.widgets ?? []) {
        if (w.name === "te_launcher") {
            w.serialize = false;
            continue;
        }
        if (w.name === "audioUI" || w.name === "audio") {
            w.serialize = false;
        }
        if (["audioUI", "audio", "project_json", "storyboard_json", "prompt_history_json", "project_version", "schema_version"].includes(w.name)) {
            if (w.name === "project_version" || w.name === "schema_version") w.serialize = false;
            // Hide the DOM widget wrapper too, so it cannot intercept canvas gestures.
            w.hidden = true;
            w.options ??= {};
            w.options.hidden = true;
            if (w.element) w.element.style.display = "none";
            w.computeSize = () => [0, -4];
            w.computeLayoutSize = () => ({ minHeight: 0, maxHeight: 0, minWidth: 0 });
        }
    }
}

function ensureTimelineApp(node) {
    if (node._teApp && !node._teApp._destroyed) {
        if (!node.widgets?.some(w => w.name === "te_launcher")) {
            node._teApp._buildLauncher();
        }
        return node._teApp;
    }
    // Node survived a forced teardown (rare) — drop stale launcher widgets
    // before constructing a fresh app that would add another.
    if (node.widgets) {
        for (let i = node.widgets.length - 1; i >= 0; i--) {
            if (node.widgets[i]?.name === "te_launcher") node.widgets.splice(i, 1);
        }
    }
    node._teApp = new CapTimelineEditorApp(node);
    return node._teApp;
}

app.registerExtension({
    name: "Capricorncd.TimelineEditor",

    async setup() {
        // Capture on `window` for timeline shortcuts. ComfyUI ChangeTracker
        // also listens on window (capture) but defers Ctrl+Z to rAF — so we
        // must patch tracker undo (see _capTePatchChangeTrackerUndo), not
        // rely on stopImmediatePropagation alone.
        window.addEventListener("keydown", onTeGlobalKeyDown, true);
        window.addEventListener("keyup", onTeGlobalKeyUp, true);
        window.addEventListener("paste", onTeGlobalPaste, true);
        hookQueuePrompt();
        hookLoadGraphData();
        // comfyAPI / ChangeTracker may boot after extension setup.
        const tryPatch = () => {
            _capTePatchChangeTrackerUndo();
            return patchChangeTrackerAgainstTabRace();
        };
        if (!tryPatch()) {
            for (const ms of [0, 200, 1000, 3000]) setTimeout(tryPatch, ms);
        }
        const bindGraphHooks = () => {
            hookGraphSerialize();
            hookGraphClear();
        };
        bindGraphHooks();

        // Subgraph open/close swaps the live canvas graph without always
        // removing parent nodes — only close the fullscreen shell here.
        const bindSetGraph = () => {
            const canvasEl = app.canvas?.canvas;
            if (!canvasEl || canvasEl._capTeSetGraphHooked) return;
            canvasEl._capTeSetGraphHooked = true;
            canvasEl.addEventListener("litegraph:set-graph", () => {
                CapTimelineEditorApp.closeOpenEditor();
            });
        };
        bindSetGraph();
        // canvas / graph may be created slightly after setup on some builds
        setTimeout(() => {
            bindGraphHooks();
            bindSetGraph();
            hookLoadGraphData();
            patchChangeTrackerAgainstTabRace();
        }, 0);
    },

    async beforeConfigureGraph() {
        // Flush first — forceCloseAll/destroy used to mark destroyed before save.
        CapTimelineEditorApp.flushOpenEditors(app.graph);
        CapTimelineEditorApp.forceCloseAll();
    },

    async afterConfigureGraph() {
        CapTimelineEditorApp.scrubGlobalUi();
        for (const node of app.graph?._nodes || []) {
            if (node.comfyClass === NODE_CLASS) await ensureTimelineApp(node)._ensureProjectIdentityForWidgets();
        }
    },

    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name !== NODE_CLASS) return;

        const onRemoved = nodeType.prototype.onRemoved;
        nodeType.prototype.onRemoved = function () {
            this._teApp?.destroy();
            this._teApp = null;
            return onRemoved?.apply(this, arguments);
        };

        const onConfigure = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function (info) {
            const named = configuredNamedValues(info);
            onConfigure?.apply(this, arguments);
            if (Object.keys(named).length) {
                for (const [k, v] of Object.entries(named)) {
                    const w = this.widgets?.find(w => w.name === k);
                    if (w) w.value = v;
                }
            }
            markNoSerialize(this, named);
            hookScalarWidgets(this);
            this._teApp?._syncScalarsToProjectJson?.();
            queueMicrotask(() => {
                const te = this._teApp;
                if (te) void te._syncPendingVideos(te._parseProjectWidgetValue().project?.id);
            });
        };

        const onSerialize = nodeType.prototype.onSerialize;
        nodeType.prototype.onSerialize = function (info) {
            onSerialize?.apply(this, arguments);
            if (!info.properties) info.properties = {};
            const named = {};
            for (const w of this.widgets ?? []) {
                if (w?.name && w.serialize !== false) named[w.name] = w.value;
            }
            info.properties.cat_named = named;
        };
    },

    async nodeCreated(node) {
        if (node.comfyClass !== NODE_CLASS) return;
        markNoSerialize(node);
        node.setSize([300, 280]);
        const te = ensureTimelineApp(node);
        hookScalarWidgets(node);
        te._syncScalarsToProjectJson();
    },
});

console.log("[CAP_TimelineEditor] extension loaded");
