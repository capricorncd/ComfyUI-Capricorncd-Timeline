import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { planClipRunLayout, clipLayoutList, relatedH3ClipIds } from '../js/editor/ClipRunValidation.js';

const makeProject = () => ({ settings: { fps: 24 }, tracks: [{ type: 'director', clips:
    [0, 1, 2].map(i => ({ id: String(i), start_ms: i * 5000, duration_ms: 5000,
        prompt: 'shot', agent: 'MiniMaxH3', reference_previous: i > 0, save_latent: i < 2, h3_motion_context_length: 22 })) }] });
const project = makeProject();
const before = JSON.stringify(project);
const frames = makeProject();
frames.media = [{id:'hero', name:'Hero', kind:'image'}, {id:'video', kind:'video'}, {id:'end', name:'End', kind:'image'}];
const shot = frames.tracks[0].clips[0];
Object.assign(shot, {clip_role:'first_last', prompt:'@Hero', media_ids:['hero','video'], media_enabled:[false,true]});
assert.deepEqual(planClipRunLayout(frames), {error:'frame_required', clip:'0'});
assert.deepEqual(planClipRunLayout(frames, ['1']), {changes:[]});
for (const marker of ['ff', 'FF', 'Ef', 'eF', 'fF', 'ef']) {
    shot.prompt = '<' + marker + (marker === marker.toLowerCase() ? '>@End' : '> 　@End');
    assert.deepEqual(planClipRunLayout(frames), {changes:[]});
}
shot.prompt = '// <FF>@Hero\n<f>@Hero <e>@Hero';
assert.equal(planClipRunLayout(frames).error, 'frame_required');
shot.media_enabled[0] = true;
assert.deepEqual(planClipRunLayout(frames), {changes:[]});
for (const prompt of ['text only', '// <FF>@Hero\ntext', '@Hero2', '<EF>@video']) {
    shot.prompt = prompt;
    assert.equal(planClipRunLayout(frames).error, 'frame_required');
}
for (const id of ['0', '1', '2']) assert.deepEqual(relatedH3ClipIds(project, id), ['0', '1', '2']);
assert.deepEqual(relatedH3ClipIds(project, 'missing'), []);
const broken = makeProject(); broken.tracks[0].clips[1].enabled = false;
assert.deepEqual(relatedH3ClipIds(broken, '0'), ['0']);
assert.deepEqual(relatedH3ClipIds(broken, '1'), []);
const gap = makeProject(); gap.tracks[0].clips[1].start_ms += 100;
assert.deepEqual(relatedH3ClipIds(gap, '0'), ['0']);
const unsaved = makeProject(); unsaved.tracks[0].clips[0].save_latent = false;
assert.deepEqual(relatedH3ClipIds(unsaved, '1'), ['0', '1', '2']);
for (const fps of [24, 25, 30, 60]) {
    const p = makeProject(); p.settings.fps = fps;
    p.tracks[0].clips[0].duration_ms = 4583;
    const original = JSON.stringify(p);
    assert.deepEqual(planClipRunLayout(p).changes, []);
    assert.equal(JSON.stringify(p), original);
}
const autoContext = makeProject();
autoContext.tracks[0].clips.forEach(c => c.h3_motion_context_length = 0);
assert.deepEqual(relatedH3ClipIds(autoContext, '1'), ['0', '1', '2']);
assert.equal(JSON.stringify(project), before);

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
function method(name, deps = {}) {
    const start = source.search(new RegExp(`    (async )?${name}\\(`));
    const end = source.indexOf('\n    }', start) + 6;
    assert(start >= 0);
    return new Function(...Object.keys(deps), `return ({${source.slice(start, end)}}).${name}`)(...Object.values(deps));
}
let accept = false, dialogs = 0, queued = 0, undo = 0;
const runtime = makeProject().tracks[0].clips.map(c => ({ id: c.id, startTime: c.start_ms / 1000, duration: 5 }));
const deps = { planClipRunLayout, clipLayoutList, T: key => key, showCapAlert: msg => { throw new Error(msg); },
    showCapConfirm: async () => { dialogs++; return accept; }, app: { queuePrompt: () => { queued++; } } };
const editor = {
    _timeline: { tracks: [{ clips: runtime }], _refresh() {} },
    _buildProject() { const p = makeProject(); p.tracks[0].clips.forEach((c, i) => Object.assign(c, {
        start_ms: Math.round(runtime[i].startTime * 1000), duration_ms: Math.round(runtime[i].duration * 1000),
    })); return p; },
    _recordUndo() { undo++; }, _decorateAllClips() {}, _refreshTimelineDuration() {}, _syncSelectedClip() {}, _saveToWidgets() {},
    _validateClipRunDurations: method('_validateClipRunDurations', deps),
};
await method('_runWorkflow', deps).call(editor);
assert.equal(queued, 1); assert.equal(undo, 0); assert.equal(dialogs, 0);
assert.equal(runtime[0].duration, 5);
accept = true;
await method('_runWorkflow', deps).call(editor);
assert.equal(queued, 2); assert.equal(undo, 0); assert.equal(dialogs, 0);
await method('_runWorkflow', deps).call(editor);
assert.equal(queued, 3); assert.equal(undo, 0); assert.equal(dialogs, 0);

let removed = false;
const removeMenu = method('_removeCtxMenu', { document: { querySelector: () => ({ remove() { removed = true; } }) } });
assert.equal(removeMenu.call({ _overlay: { querySelector: () => null }, _fontPicker: { close: () => false }, _setTrackMenuHighlight() {} }), false);
assert.equal(removed, false);

let batches = [], relatedChoice = false;
const relatedEditor = {
    _timeline: { getSelectedClips: () => [{ id: '2' }, { id: '0' }, { id: 'audio' }] },
    _buildProject: makeProject,
    _listActiveVisualClips: () => makeProject().tracks[0].clips,
    _runAllActiveClipsDownstream: async ({ clips }) => batches.push(clips.map(c => c.id)),
};
const runSelected = method('_runSelectedClipsDownstream', deps);
await runSelected.call(relatedEditor);
assert.deepEqual(batches, [['0', '2']]);
batches = [];
const confirmRelated = method('_confirmRelatedClipRun', {
    ...deps, relatedH3ClipIds, showCapConfirm: async () => relatedChoice,
});
assert.equal(await confirmRelated.call(relatedEditor, { id: '1' }), 'cancel');
assert.deepEqual(batches, []);
relatedChoice = 'alternate';
assert.equal(await confirmRelated.call(relatedEditor, { id: '1' }), 'single');
assert.deepEqual(batches, []);
relatedChoice = true;
assert.deepEqual((await confirmRelated.call(relatedEditor, { id: '1' })).map(c => c.id), ['0', '1', '2']);
assert.deepEqual(batches, [], 'confirming the chain must not queue individual workflows');
assert.equal(relatedEditor._relatedClipConfirmOpen, false);
relatedEditor._relatedClipConfirmOpen = true;
assert.equal(await confirmRelated.call(relatedEditor, { id: '1' }), 'cancel');
console.log('H3 run layout: boundaries, fixed duration, idempotence, scope, cancellation and confirmation passed');

const independent = makeProject();
independent.tracks[0].clips.forEach(c => delete c.reference_previous);
assert.deepEqual(relatedH3ClipIds(independent, '1'), ['1']);
independent.tracks[0].clips.forEach(c => c.reference_previous = false);
assert.deepEqual(relatedH3ClipIds(independent, '1'), ['1']);
