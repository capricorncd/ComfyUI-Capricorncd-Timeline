import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
const utils = readFileSync(new URL('../js/timeline/utils.js', import.meta.url), 'utf8');
const normalizePlaybackRate = new Function('clamp', `return ${utils.match(/export const normalizePlaybackRate = ([\s\S]*?);/)[1]}`)(
    (v, a, b) => Math.max(a, Math.min(b, v)));
const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
function method(name) {
    const start = source.indexOf('    ' + name + '(');
    return new Function('normalizePlaybackRate', 'return ({' + source.slice(start, source.indexOf('\n    }', start) + 6) + '}).' + name)(normalizePlaybackRate);
}
const start = source.indexOf('function normalizeGeneratedVideo(');
const normalize = new Function('normalizeOutputVideoPath', 'normalizeClipVolume', 'genVideoUid', 'normalizePlaybackRate',
    source.slice(start, source.indexOf('\n}', start) + 2) + ';return normalizeGeneratedVideo;')(file => file, v => v ?? 1, () => 'video', normalizePlaybackRate);
const row = normalize({ id: 'video', file: 'video.mp4', media_scale: 75, media_offset_x: 12.5, media_offset_y: -20 });
assert.deepEqual([row.media_scale, row.media_offset_x, row.media_offset_y], [75, 12.5, -20]);
const restored = normalize(JSON.parse(JSON.stringify(row)));
assert.deepEqual(restored, row);
assert.equal(normalize({ file: 'video.mp4' }).media_scale, 100);
assert.equal(normalize({ file: 'video.mp4', media_scale: 500 }).media_scale, 300);
const clip = { id: 'selected', track: { locked: false } };
let saved = 0, rendered = 0;
const app = { _genEditState: { timeline: { getSelectedClips: () => [clip] }, audioMap: new Map(),
    clipMap: new Map([[clip.id, row.id]]), draft: [row] },
    _pullGenEditDraftFromTimeline() {}, _applyGenEditChanges() { saved++; }, _scheduleGenEditPreview() { rendered++; } };
const output = {};
const input = { dataset: { genTransform: 'media_offset_x' }, min: '-100', max: '100', value: '35.5',
    closest: () => ({ querySelector: () => output }) };
method('_onGenEditTransformInput').call(app, input);
assert.equal(row.media_offset_x, 35.5);
assert.equal(output.textContent, '35.5%');
assert.equal(saved, 1);
assert.equal(rendered, 1);
clip.track.locked = true;
input.value = '50';
method('_onGenEditTransformInput').call(app, input);
assert.equal(saved, 1);
clip.track.locked = false;
app._genEditState.audioMap.set(clip.id, 'audio');
method('_onGenEditTransformInput').call(app, input);
assert.equal(saved, 1);

const calls = [];
const ctx = { save() {}, restore() {}, translate(...args) { calls.push(['translate', ...args]); }, scale(...args) { calls.push(['scale', ...args]); } };
method('_drawMediaLayer').call({ _drawContain: () => true }, ctx, {}, 1000, 500,
    { mediaScale: 75, mediaOffsetX: 10, mediaOffsetY: -20 });
assert.deepEqual(calls, [['translate', 600, 150], ['scale', 0.75, 0.75], ['translate', -500, -250]]);
const layers = method('_collectGenEditPreviewLayers').call({ _meta: new Map(), _genEditState: { draft: [row] },
    _genEditParentDuration: () => 5, _findClipById: () => ({ name: 'Clip' }), _genEffectiveDurationSec: () => 5 }, 1);
assert.equal(layers[0].transform, row);
assert(source.includes('media_scale: v.media_scale ?? 100'));
console.log('Trim video transform: defaults, persistence, bounds, locked/audio guards and preview coordinates passed');

row.duration_sec = 10;
row.trim_in_sec = 2;
row.trim_out_sec = 10;
row.playback_rate = 2;
assert.equal(method('_genEffectiveDurationSec')(row), 4);
assert.equal(normalize(JSON.parse(JSON.stringify(row))).playback_rate, 2);
clip.startTime = 1;
clip.duration = 4;
clip.playbackRate = 2;
clip._applyPosition = () => {};
clip.track.clips = [clip];
app._genEditState.audioMap.clear();
Object.assign(app._genEditState.timeline, { duration: 12, _refresh() {} });
Object.assign(app, { genEditSpeed: { value: '0.5' }, genEditSpeedValue: {},
    _genEditParentDuration: () => 10, _genEditTimelineDuration: () => 18, _syncGenEditOutOfBoundsUI() {} });
method('_onGenEditSpeedInput').call(app);
assert.equal(clip.duration, 16);
assert.equal(clip.playbackRate, 0.5);
assert.equal(row.trim_in_sec, 2);
assert.equal(row.trim_out_sec, 10);
assert.equal(row.playback_rate, 0.5);
assert.equal(app.genEditSpeedValue.textContent, '0.5×');
assert.equal(app._genEditState.timeline.duration, 18);
clip.track.locked = true;
app.genEditSpeed.value = '4';
method('_onGenEditSpeedInput').call(app);
assert.equal(row.playback_rate, 0.5);
console.log('Trim speed changes duration while preserving source trims and persists across normalization');

const flipped = normalize({file:'video.mp4',flip_horizontal:true});
assert.equal(normalize(JSON.parse(JSON.stringify(flipped))).flip_horizontal,true);
assert.equal(normalize({file:'video.mp4'}).flip_horizontal,false);
app._genEditState.audioMap.clear();
clip.track.locked = false;
method('_onGenEditTransformInput').call(app,{type:'checkbox',checked:true,dataset:{genTransform:'flip_horizontal'}});
assert.equal(row.flip_horizontal,true);
calls.length = 0;
method('_drawMediaLayer').call({_drawContain:()=>true},ctx,{},1000,500,
    {mediaScale:75,mediaOffsetX:10,mediaOffsetY:-20,mediaFlipHorizontal:true});
assert.deepEqual(calls,[['translate',600,150],['scale',-0.75,0.75],['translate',-500,-250]]);
console.log('Horizontal flip: saved child state, checkbox updates and mirrored preview preserving offsets passed');

const mainMeta = {};
let mainChanged;
const mainCalls = [];
const main = {_selClip:{track:{locked:false}},mediaFlipInput:{checked:true,addEventListener(type,fn){mainChanged=fn;}},
    _ensureClipMeta:()=>mainMeta,_recordUndo:()=>mainCalls.push('undo'),
    _saveToWidgets:()=>mainCalls.push('save'),_renderProgramPreview:()=>mainCalls.push('render')};
const bindStart = source.indexOf('        this.mediaFlipInput.addEventListener(');
new Function(source.slice(bindStart,source.indexOf('\n        });',bindStart)+12)).call(main);
mainChanged();
assert.equal(mainMeta.mediaFlipHorizontal,true);
assert.deepEqual(mainCalls,['undo','save','render']);
main._selClip.track.locked = true;
mainCalls.length = 0;
mainChanged();
assert.deepEqual(mainCalls,[]);
const resource = {id:'image',kind:'image',file:'reference.png'};
const catalog = {_parseMediaMeta:method('_parseMediaMeta'),_ensureMedia:()=>resource,_findMedia:()=>resource,
    _mediaStarsId:()=>resource.id,_mediaStarsByDir:{},_saveMediaStarsForDir(){}};
method('_writeMediaMeta').call(catalog,'image',resource.file,{name:'Reference',flipHorizontal:true});
assert.equal(resource.flip_horizontal,true);
assert.equal(method('_getMediaMeta').call(catalog,'image',resource.file).flipHorizontal,true);
console.log('Main and reference controls: undo, persistence, locking and material metadata round trip passed');
