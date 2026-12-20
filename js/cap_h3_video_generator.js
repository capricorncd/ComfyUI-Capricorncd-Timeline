import { app } from "../../scripts/app.js";

const RETIRED_WINDOW_WIDGETS = ["long_video_mode", "context_length", "context_overlap", "sequential_steps", "carry_frames"];
const INPUT_ORDER = [
    "model", "base_model", "clip", "vae", "audio_vae", "data_json", "sampling_config", "audio_refine_config", "face_refine_config", "interpolation_config", "overlap_window_config",
    "steps", "attention", "ref_image_size", "max_segment_seconds",
    "second_sampling", "first_pass_megapixels", "preview_sampling_batch", "upscaler_model", "refine_sigmas",
    "sampling_preview", "preview_tiny_vae",
    "generate_audio", "chain_all_clips",
    "compose_final", "concat_full_videos", "pika_flex",
];
const WIDGET_ORDER = INPUT_ORDER.slice(INPUT_ORDER.indexOf("steps"));
const MIGRATION_DEFAULTS = {chain_all_clips: false, preview_sampling_batch: 1, max_segment_seconds: 15, ref_image_size: "match", pika_flex: false};
const rank = name => {
    const index = INPUT_ORDER.indexOf(name);
    return index < 0 ? INPUT_ORDER.length : index;
};

function arrangeInputs(node, inputRank) {
    node.inputs?.sort((a, b) => inputRank(a.name) - inputRank(b.name));
    node.inputs?.forEach((input, slot) => {
        const link = node.graph?.getLink(input.link);
        if (link && String(link.target_id) === String(node.id)) link.target_slot = slot;
    });
}

function arrange(node) {
    // Saved graphs can still have links to the former inline window widgets.
    for (let slot = (node.inputs?.length ?? 0) - 1; slot >= 0; slot--) {
        const input = node.inputs[slot];
        if (RETIRED_WINDOW_WIDGETS.includes(input.name) && (input.link == null || node.graph?.getLink(input.link))) {
            node.removeInput(slot);
        }
    }
    arrangeInputs(node, rank);
    node.widgets?.sort((a, b) => rank(a.name) - rank(b.name));
    node.setDirtyCanvas?.(true, true);
}

app.registerExtension({
    name: "Capricorncd.H3VideoGeneratorLayout",
    async beforeRegisterNodeDef(nodeType, nodeData) {
        if (nodeData.name === "CAP_H3OverlapWindowConfig") {
            const configure = nodeType.prototype.configure;
            nodeType.prototype.configure = function (info) {
                if (this.widgets[0]?.name === "enabled") return configure.call(this, info);
                // Older graphs saved enabled first. The new first value is the sampling mode.
                const values = info.widgets_values;
                if (Array.isArray(values) && typeof values[0] === "boolean") {
                    info = {...info, widgets_values: [...values.slice(1), values[0]]};
                }
                const result = configure.call(this, info);
                if (this.inputs?.[0]?.name === "enabled") {
                    // Paste and graph loading install links after configure returns.
                    requestAnimationFrame(() => arrangeInputs(this, name => Number(name === "enabled")));
                }
                return result;
            };
            return;
        }
        if (nodeData.name !== "CAP_H3VideoGenerator") return;
        const schemaOrder = [
            ...Object.keys(nodeData.input?.required ?? {}),
            ...Object.keys(nodeData.input?.optional ?? {}),
        ].filter(name => WIDGET_ORDER.includes(name) || name === "strict_keyframes");

        const created = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function () {
            created?.apply(this, arguments);
            arrange(this);
        };

        const configure = nodeType.prototype.configure;
        nodeType.prototype.configure = function (info) {
            // LiteGraph saves widget values positionally; restore by the saved names.
            const inputWidgets = info.inputs?.filter(input => input.widget?.name)
                .map(input => input.widget.name) ?? [];
            const legacyOrder = schemaOrder.filter(name => !["preview_sampling_batch", "concat_full_videos", "ref_image_size", "max_segment_seconds", "pika_flex"].includes(name))
                .map(name => name === "chain_all_clips" ? "normalize_audio" : name);
            if (!info.properties?.cap_h3_widget_order && info.widgets_values?.length >= legacyOrder.length + 1) {
                legacyOrder.splice(legacyOrder.indexOf("normalize_audio"), 0, "audio_refine", "audio_refine_steps");
                if (typeof info.widgets_values[2] === "boolean") {
                    legacyOrder.splice(legacyOrder.indexOf("steps") + 1, 0, "strict_keyframes");
                }
            }
            const values = new Map();
            if (Array.isArray(info.widgets_values)) {
                const positional = info.widgets_values;
                const orders = [info.properties?.cap_h3_widget_order, inputWidgets].filter(Array.isArray);
                let order = orders.find(names => names.length === positional.length);
                if (!order) {
                    // Some workflows list the segment limit but store second_sampling in its place.
                    const withLimit = orders.find(names => {
                        const limit = names.indexOf("max_segment_seconds");
                        return names.length === positional.length + 1 && limit >= 0
                            && names[limit + 1] === "second_sampling" && typeof positional[limit] === "boolean";
                    });
                    order = withLimit?.filter(name => name !== "max_segment_seconds") ?? legacyOrder.slice(0, positional.length);
                }
                if (order.length === positional.length) order.forEach((name, i) => values.set(name, positional[i]));
            }
            for (const [name, value] of Object.entries(info.widgets_values_named ?? {})) values.set(name, value);
            const restored = new Map();
            if (values.size) {
                const widgets = this.widgets.filter(widget => widget.serialize !== false);
                for (const name of WIDGET_ORDER) {
                    if (values.has(name)) restored.set(name, values.get(name));
                    else if (Object.hasOwn(MIGRATION_DEFAULTS, name)) restored.set(name, MIGRATION_DEFAULTS[name]);
                }
                info = {...info, widgets_values_named: {...info.widgets_values_named, ...Object.fromEntries(restored)},
                    widgets_values: widgets.map(w => restored.has(w.name) ? restored.get(w.name)
                        : values.has(w.name) ? values.get(w.name) : w.value)};
            }
            if (info.inputs) {
                const inputs = info.inputs.filter(input => !["selflift_config", "motion_deblur"].includes(input.name));
                for (const name of ["overlap_window_config", "max_segment_seconds"]) {
                    const input = this.inputs?.find(input => input.name === name);
                    if (input && !inputs.some(saved => saved.name === name)) {
                        // Live slots reference their owner node. Only add workflow fields here.
                        const slot = {name, type: input.type, shape: input.shape, localized_name: input.localized_name, link: null};
                        if (input.widget) slot.widget = {name: input.widget.name};
                        inputs.push(slot);
                    }
                }
                info = {...info, inputs};
            }
            configure?.call(this, info);
            // Frontends with positional widget migration can shift the values again inside configure.
            for (const widget of this.widgets) {
                if (restored.has(widget.name) && widget.value !== restored.get(widget.name)) widget.value = restored.get(widget.name);
            }
            // Graph loading/paste installs links after node.configure returns.
            requestAnimationFrame(() => arrange(this));
        };

        const serialize = nodeType.prototype.onSerialize;
        nodeType.prototype.onSerialize = function (info) {
            serialize?.apply(this, arguments);
            info.properties ??= {};
            info.properties.cap_h3_widget_order = this.widgets
                .filter(widget => widget.serialize !== false).map(widget => widget.name);
        };
    },
    loadedGraphNode(node) {
        if (node.comfyClass === "CAP_H3VideoGenerator") arrange(node);
    },
});
