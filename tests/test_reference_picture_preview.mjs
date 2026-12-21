import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
const start = source.indexOf('    _collectPreviewLayers(');
const collect = new Function('isDirectorTrackType', 'isMediaTrackType', 'referenceTimeline', 'normalizePlaybackRate',
    `return ({${source.slice(start, source.indexOf('\n    }', start) + 6)}})._collectPreviewLayers`)(
    type => type === 'image', type => type === 'video', (app, clip) => app._meta.get(clip.id).referenceTimeline, rate => rate || 1);
const itemStart = source.indexOf('    _clipPreviewItemAtTime(');
const itemAtTime = new Function(`return ({${source.slice(itemStart, source.indexOf('\n    }', itemStart) + 6)}})._clipPreviewItemAtTime`)();
const picture = {id: 'picture', startTime: 0, endTime: 10, duration: 10};
const video = {id: 'video', startTime: 0, endTime: 10};
const pictureMeta = {items: [{kind: 'image', file: 'one.png'}, {kind: 'image', file: 'two.png'}],
    referenceTimeline: {videos: [], audios: [{file: 'music.wav'}]}};
const videoMeta = {items: [{kind: 'video', file: 'reference.mp4'}], referenceTimeline: {
    videos: [{file: 'reference.mp4', trim_in_sec: 2, trim_out_sec: 7, edit_start_sec: 0}], audios: []}};
const app = {
    _allRenderableTracks: () => [{id: 'top', type: 'image', clips: [picture]}, {id: 'bottom', type: 'image', clips: [video]}],
    _trackInfo: new Map(), _meta: new Map([['picture', pictureMeta], ['video', videoMeta]]),
    _clipUsesGeneratedPreview: meta => meta.previewMode === 'generated', _clipGeneratedVideos: meta => meta.generatedVideos || [],
    _genEffectiveDurationSec: row => (row.trim_out_sec - row.trim_in_sec),
    _enabledClipItems: meta => meta.items, _clipPreviewItemAtTime: itemAtTime,
};
let layers = collect.call(app, 1);
assert.deepEqual(layers.map(row => row.file), ['reference.mp4'], 'Audio-only references leave the lower track visible');
assert.deepEqual(collect.call(app, 6), [], 'Neither audio-only references nor video gaps show pictures');
pictureMeta.referenceTimeline.audios = [];
pictureMeta.referenceTimeline.videos = [{file:'manual.mp4', media_id:'manual', edit_start_sec:2, trim_in_sec:3, trim_out_sec:5}];
assert.deepEqual(collect.call(app, 1).map(row => row.file), ['reference.mp4']);
assert.deepEqual(collect.call(app, 2).map(row => row.file), ['reference.mp4', 'manual.mp4'],
    'Video placed in the trim editor plays independently of image mentions');
assert.deepEqual(collect.call(app, 4).map(row => row.file), ['reference.mp4']);
pictureMeta.referenceTimeline.videos = [{file: 'disabled.mp4', enabled: false}];
assert.deepEqual(collect.call(app, 6), [], 'Disabling a reference track must not start a slideshow');
pictureMeta.previewMode = 'generated';
pictureMeta.generatedVideos = [{file: 'final.mp4', trim_in_sec: 0, trim_out_sec: 10}];
layers = collect.call(app, 1);
assert.deepEqual(layers.map(row => row.file), ['reference.mp4', 'final.mp4']);
assert(!layers.some(row => row.kind === 'image'), 'A Clip in generated preview mode does not also show its own reference pictures');
pictureMeta.previewMode = 'media';
pictureMeta.referenceTimeline.videos = [];
// A prompt-only video outside the trim timeline must not take a picture slot.
pictureMeta.items.push({kind:'video', file:'unplaced.mp4'});
layers = collect.call(app, 1);
assert.deepEqual(layers.map(row => row.kind), ['generated', 'image']);
assert.equal(collect.call(app, 4.99)[1].item.file, 'one.png');
assert.equal(collect.call(app, 5)[0].item.file, 'two.png', 'Without reference media, pictures divide this Clip equally');
const drawStart = source.indexOf('    _drawPreviewLayersOnce(');
const draw = new Function(`return ({${source.slice(drawStart, source.indexOf('\n    }', drawStart) + 6)}})._drawPreviewLayersOnce`)();
const painted = [];
Object.assign(app, {
    _ensurePreviewVideo: file => ({key: file, el: {file}}), _syncPreviewVideo() {}, _previewVideoCanDraw: () => true,
    _imgUrl: file => file, _ensurePreviewImage: file => ({ready: true, el: {file}}),
    _findMediaById: () => null,
    _drawCover: (ctx, media) => { painted.push(media.file); return true; },
    _drawMediaLayer: (ctx, media) => { painted.push(media.file); return true; },
});
assert(draw.call(app, {save() {}, restore() {}}, 864, 480, 1, {layers}));
assert.deepEqual(painted, ['reference.mp4', 'one.png'], 'Drawing must keep the upper picture layer above the lower reference video');
console.log('Reference videos, multi-picture previews and generated mode remain independent per Clip.');
