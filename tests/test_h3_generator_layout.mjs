import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

let extension;
const pending = [];
const scope = {app: {registerExtension: e => extension = e}, requestAnimationFrame: cb => pending.push(cb)};
vm.runInNewContext(readFileSync(new URL('../js/cap_h3_video_generator.js', import.meta.url), 'utf8')
    .replace(/^import .*;\r?\n/gm, ''), scope);
const oldWidgets = ['steps', 'strict_keyframes', 'second_sampling', 'first_pass_megapixels',
    'upscaler_model', 'refine_sigmas', 'audio_refine', 'audio_refine_steps', 'normalize_audio',
    'attention', 'compose_final', 'sampling_preview', 'preview_tiny_vae', 'generate_audio'];
const currentWidgets = [...oldWidgets.filter(name => !['strict_keyframes', 'audio_refine', 'audio_refine_steps'].includes(name)).map(name => name === 'normalize_audio' ? 'chain_all_clips' : name), 'preview_sampling_batch'];
const expected = ['steps', 'attention', 'second_sampling', 'first_pass_megapixels', 'preview_sampling_batch',
    'upscaler_model', 'refine_sigmas', 'sampling_preview', 'preview_tiny_vae', 'generate_audio',
    'chain_all_clips', 'compose_final'];
const oldInputs = ['model', 'clip', 'vae', 'audio_vae', 'data_json', 'base_model']
    .map((name, i) => ({name, link: i + 1}));
const savedInputs = [...oldInputs, ...oldWidgets.map(name => ({name, widget: {name}, link: null}))];
class Node {
    constructor() {
        this.id = 9;
        this.comfyClass = 'CAP_H3VideoGenerator';
        this.inputs = structuredClone(oldInputs);
        this.widgets = currentWidgets.map(name => ({name, value: name === 'preview_sampling_batch' ? 1 : `default:${name}`}));
        this.widgets.push({name: 'stv_ui', serialize: false});
    }
    configure(info) {
        if (info.inputs) this.inputs = JSON.parse(JSON.stringify(info.inputs));
        const positional = [...(info.widgets_values ?? [])];
        if (this.skipSegmentSlot) positional.splice(this.widgets.findIndex(w => w.name === 'max_segment_seconds'), 1);
        positional.forEach((value, i) => this.widgets[i].value = value);
    }
}
await extension.beforeRegisterNodeDef(Node, {name: 'CAP_H3VideoGenerator', input: {
    required: Object.fromEntries(currentWidgets.slice(0, 7).map(name => [name, {}])),
    optional: Object.fromEntries(currentWidgets.slice(7).map(name => [name, {}])),
}});
const node = new Node();
node.onNodeCreated();
assert.deepEqual(node.inputs.map(i => i.name), ['model', 'base_model', 'clip', 'vae', 'audio_vae', 'data_json']);
assert.deepEqual(node.widgets.map(w => w.name), [...expected, 'stv_ui']);
const values = Object.fromEntries(oldWidgets.map(name => [name, `saved:${name}`]));
values.second_sampling = true;
values.strict_keyframes = false;
values.chain_all_clips = false;
values.normalize_audio = true;
values.preview_sampling_batch = 1;
values.face_refine = false;
for (const inputs of [savedInputs, oldInputs, [...oldInputs, {name: 'steps', widget: {name: 'steps'}}]]) {
    node.configure({inputs, widgets_values: oldWidgets.map(name => values[name])});
    const links = new Map(oldInputs.map(input => [input.link, {target_id: 9, target_slot: -1}]));
    node.graph = {getLink: id => links.get(id)};
    pending.splice(0).forEach(cb => cb());
    assert.deepEqual(node.inputs.slice(0, 6).map(i => i.name), ['model', 'base_model', 'clip', 'vae', 'audio_vae', 'data_json']);
    node.inputs.forEach((input, i) => {if (input.link) assert.equal(links.get(input.link).target_slot, i);});
    expected.forEach(name => assert.equal(node.widgets.find(w => w.name === name).value, values[name]));
}
node.configure({properties: {cap_h3_widget_order: expected},
    widgets_values: expected.map(name => values[name])});
pending.splice(0).forEach(cb => cb());
expected.forEach(name => assert.equal(node.widgets.find(w => w.name === name).value, values[name]));
const serialized = {widgets_values: expected.map(name => values[name])};
node.onSerialize(serialized);
assert.deepEqual(Array.from(serialized.properties.cap_h3_widget_order), expected);
node.configure(serialized);
pending.splice(0).forEach(cb => cb());
expected.forEach(name => assert.equal(node.widgets.find(w => w.name === name).value, values[name]));
node.configure({inputs: oldInputs, widgets_values: oldWidgets.map(name => values[name])});
pending.splice(0).forEach(cb => cb());
extension.loadedGraphNode(node);
assert.equal(node.widgets.at(-1).name, 'stv_ui');
assert.equal(node.widgets.at(-2).name, 'compose_final');
console.log('H3 layout: adjacent models, ordered options, preserved values/links and reload passed.');

const previousOrder = [...expected];
previousOrder.splice(previousOrder.indexOf('refine_sigmas') + 1, 0, 'motion_deblur', 'face_refine', 'frame_interpolation');
node.configure({properties: {cap_h3_widget_order: previousOrder},
    widgets_values: previousOrder.map(name => ['motion_deblur', 'face_refine', 'frame_interpolation'].includes(name) ? true : values[name])});
pending.splice(0).forEach(cb => cb());
expected.forEach(name => assert.equal(node.widgets.find(w => w.name === name).value, values[name]));
assert.ok(!node.widgets.some(w => ['motion_deblur', 'face_refine', 'frame_interpolation'].includes(w.name)));

node.inputs.push({name: 'interpolation_config', link: null});
node.onNodeCreated();
assert.equal(node.inputs.findIndex(i => i.name === 'interpolation_config'), 6);
assert.ok(!node.widgets.some(w => w.name.startsWith('rife_')));

node.configure({properties: {cap_h3_widget_order: expected.map(n => n === 'chain_all_clips' ? 'normalize_audio' : n)},
    widgets_values: expected.map(n => n === 'chain_all_clips' ? true : values[n])});
assert.equal(node.widgets.find(w => w.name === 'chain_all_clips').value, false, 'old normalization true must not enable chaining');
node.configure({properties: {cap_h3_widget_order: expected}, widgets_values: expected.map(n => n === 'chain_all_clips' ? true : values[n])});
assert.equal(node.widgets.find(w => w.name === 'chain_all_clips').value, true, 'new chaining choice survives reload');

node.configure({inputs: [...oldInputs, {name: 'auto_prompt_config', link: null}, {name: 'selflift_config', link: 99}, {name: 'motion_deblur', widget: {name: 'motion_deblur'}, link: null}],
    properties: {cap_h3_widget_order: previousOrder},
    widgets_values: previousOrder.map(name => name === 'motion_deblur' ? true : values[name])});
pending.splice(0).forEach(cb => cb());
assert.ok(!node.inputs.some(input => ['selflift_config', 'motion_deblur'].includes(input.name)));
assert.ok(node.inputs.some(input => input.name === 'auto_prompt_config'));
expected.forEach(name => assert.equal(node.widgets.find(w => w.name === name).value, values[name]));

node.configure({inputs: [...oldInputs, ...previousOrder.map(name => ({name, widget: {name}, link: null}))],
    widgets_values: previousOrder.map(name => name === 'motion_deblur' ? true : values[name])});
pending.splice(0).forEach(cb => cb());
expected.forEach(name => assert.equal(node.widgets.find(w => w.name === name).value, values[name]));

const windowWidgets = ['long_video_mode', 'context_length', 'context_overlap', 'sequential_steps', 'carry_frames'];
class OverlapWindowNode {
    id = 7;
    widgets = [...windowWidgets, 'enabled'].map(name => ({name}));
    configure(info) {
        this.inputs = structuredClone(info.inputs);
        info.widgets_values.forEach((value, i) => this.widgets[i].value = value);
    }
}
await extension.beforeRegisterNodeDef(OverlapWindowNode, {name: 'CAP_H3OverlapWindowConfig'});
for (const enabled of [true, false]) {
    const config = new OverlapWindowNode();
    const inputs = ['enabled', ...windowWidgets].map((name, link) => ({name, link}));
    const links = inputs.map(({link}) => ({target_id: config.id, target_slot: link}));
    const params = ['sequential', 158, 56, 4, 22];
    config.configure({inputs, widgets_values: [enabled, ...params]});
    config.graph = {getLink: id => links[id]};
    pending.splice(0).forEach(cb => cb());
    assert.deepEqual(config.inputs.map(input => input.name), [...windowWidgets, 'enabled']);
    for (const input of inputs) assert.equal(config.inputs[links[input.link].target_slot].name, input.name);
    assert.deepEqual(config.widgets.map(w => w.value), [...params, enabled]);
    config.configure({inputs: config.inputs, widgets_values: [...params, enabled]});
    assert.deepEqual(config.widgets.map(w => w.value), [...params, enabled]);
}

const oldOrder = [...expected.slice(0, 2), ...windowWidgets, ...expected.slice(2)];
for (const hasInlineWindows of [true, false]) {
    const generator = new Node();
    generator.widgets.push({name: 'max_segment_seconds', value: 15});
    // LiteGraph slots point back to the node. Widgets do too.
    generator.widgets[0]._node = generator;
    generator.inputs.push({name: 'overlap_window_config', type: 'CAP_H3_OVERLAP_WINDOW_CONFIG', link: null, _node: generator},
        {name: 'max_segment_seconds', type: 'FLOAT', link: null, widget: {name: 'max_segment_seconds'}, _node: generator});
    generator.onNodeCreated();
    const order = hasInlineWindows ? oldOrder : [...expected, 'max_segment_seconds'];
    const inputs = [...oldInputs, ...order.map(name => ({name, widget: {name},
        link: name === 'context_length' ? 31 : name === 'max_segment_seconds' ? 32 : null}))];
    const links = new Map(inputs.filter(input => input.link).map(input => [input.link, {target_id: 9, target_slot: inputs.indexOf(input)}]));
    generator.removeInput = slot => { links.delete(generator.inputs[slot].link); generator.inputs.splice(slot, 1); };
    generator.configure({inputs, properties: {cap_h3_widget_order: order},
        widgets_values: order.map(name => name === 'max_segment_seconds' ? 10 : name === 'long_video_mode' ? 'joint' : values[name])});
    generator.graph = {getLink: id => links.get(id)};
    pending.splice(0).forEach(cb => cb());
    assert.equal(generator.inputs.find(i => i.name === 'overlap_window_config').link, null);
    assert.deepEqual(generator.inputs.find(i => i.name === 'max_segment_seconds').widget, {name: 'max_segment_seconds'});
    assert.equal(generator.widgets.find(w => w.name === 'max_segment_seconds').value, hasInlineWindows ? 15 : 10);
    expected.forEach(name => assert.equal(generator.widgets.find(w => w.name === name).value, values[name]));
    assert.ok(!generator.inputs.some(i => windowWidgets.includes(i.name)));
    if (hasInlineWindows) assert.ok(!links.has(31));
    else assert.equal(generator.inputs[links.get(32).target_slot].name, 'max_segment_seconds');
    generator.inputs.forEach((input, i) => { if (input.link) assert.equal(links.get(input.link).target_slot, i); });
}

// Legacy positional restoration can consume one fewer slot than the current H3 node.
const h3Values = {
    steps: '8', attention: 'comfy kitchen attention', ref_image_size: 'max', max_segment_seconds: 12.5,
    second_sampling: false, first_pass_megapixels: 0.4, preview_sampling_batch: 3,
    upscaler_model: 'minimax_h3_latent_upscaler_3d_fp16.safetensors', refine_sigmas: '0.9035, 0.3158, 0.0000',
    sampling_preview: true, preview_tiny_vae: 'taeh3.safetensors', generate_audio: true,
    chain_all_clips: false, compose_final: false, concat_full_videos: false,
};
const names = Object.keys(h3Values);
const withoutLimit = names.filter(name => name !== 'max_segment_seconds');
const beforeExtraction = [...withoutLimit.slice(0, 3), ...windowWidgets, ...withoutLimit.slice(3)];
const generator = new Node();
generator.widgets = ['pika_flex', ...names].map(name => ({name, value: undefined}));
generator.onNodeCreated();
assert.equal(generator.widgets.at(-1).name, 'pika_flex');
generator.skipSegmentSlot = true;
for (const [order, positional, named, limit] of [
    [[...names, 'pika_flex'], [...Object.values(h3Values), true], undefined, 12.5],
    [names, Object.values(h3Values), undefined, 12.5],
    [names, withoutLimit.map(name => h3Values[name]), undefined, 15],
    [beforeExtraction, beforeExtraction.map(name => h3Values[name] ?? 'old'), undefined, 15],
    [names, [...Object.values(h3Values).slice(0, 3), ...withoutLimit.slice(3).map(n => h3Values[n]), null], h3Values, 12.5],
]) {
    const assertValues = () => assert.deepEqual(Object.fromEntries(generator.widgets.map(w => [w.name, w.value])),
        {...h3Values, max_segment_seconds: limit, pika_flex: order.includes('pika_flex')});
    generator.configure({properties: {cap_h3_widget_order: order}, widgets_values: positional, widgets_values_named: named});
    assertValues();
    const saved = {widgets_values: generator.widgets.map(w => w.value)};
    generator.onSerialize(saved);
    generator.configure(JSON.parse(JSON.stringify(saved)));
    assertValues();
}
