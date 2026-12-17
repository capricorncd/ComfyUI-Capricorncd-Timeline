import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { TimelineHistory } from '../js/editor/TimelineHistory.js';
const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
let answer = true, asks = [];
const confirm = async (message, options) => {
    asks.push({message, options});
    return typeof answer === 'function' ? answer() : answer;
};
const method = name => {
    const at = source.search(new RegExp('    (?:async )?' + name + '\\('));
    assert(at >= 0);
    return new Function('showCapConfirm', 'T',
        'return ({' + source.slice(at, source.indexOf('\n    }', at) + 6) + '}).' + name)(
        confirm, (key, vars) => ({key, ...vars}));
};
function fixture() {
    asks = []; answer = true;
    const tracks = ['image', 'image', 'image', 'video', 'audio', 'text'].map((type, i) => ({
        type, locked: i === 1, visible: i !== 2,
        clips: [{id: String(i), startTime: i * 5, duration: 5}],
    }));
    const app = {
        _timeline: {tracks, _playing:true, currentTime: 4.25}, _loadSeq: 1,
        _meta: new Map(tracks.map((track, i) => [String(i), {
            generatedVideos: [{id:'v'+i, file:'same.mp4', enabled:i !== 2, muted:i === 1}, {id:'tail'+i, file:'next.mp4', h3_context_tail:true}],
            previewMode:'generated', disabled:i === 2, prompt:'keep prompt', seed:42,
            items:[{kind:'video', file:'reference.mp4'}], genEditAudios:[{file:'same.mp4', from_gen_id:'v'+i}],
        }])),
        _allImageTracks() { return this._timeline.tracks.filter(track => track.type === 'image'); },
        _clipsWithGeneratedVideoLinks: method('_clipsWithGeneratedVideoLinks'),
        _clearAllGeneratedVideoLinks: method('_clearAllGeneratedVideoLinks'),
        _clearGeneratedVideoLinks: method('_clearGeneratedVideoLinks'),
        _clearClipGeneratedVideoLinks: method('_clearClipGeneratedVideoLinks'),
        _genEditState: {clipId:'0'}, _genVideoState: {clipId:'1'}, _resourceGenPreview: {clipId:'2'},
        _outputVideosClipId:'0', _outputPickerKind:'video',
        _closeGenEditModal() { this.editClosed = true; },
        _closeGenVideoModal() { this.videoClosed = true; },
        _stopResourceGenProgramPreview() { this.hoverStopped = true; },
        _hideOutputVideoHoverPreview() {},
        _decorateClip() { assert.equal(this._clipsWithGeneratedVideoLinks().length, 0, 'clear the whole chain before refreshing'); },
        _syncClipPrimaryAppearance() {},
        _updateClipInfoPanel() { this.panelUpdated = true; },
        _renderOutputVideosPicker() { this.pickerUpdated = true; },
        _updateEditModeToolbar() { this.toolbarUpdated = true; },
        _saveToWidgets() { this.saves = (this.saves || 0) + 1; },
        _scheduleProgramPreview() { this.previewUpdated = true; },
        _startAudioPlayback() { this.audioRestarted = true; },
    };
    app._selClip = tracks[0].clips[0];
    app.history = new TimelineHistory({
        capture: () => structuredClone([...app._meta]),
        restore: snapshot => { app._meta = new Map(snapshot); },
        onChange() {},
    });
    app._recordUndo = () => { app.history.record(); app.undos = (app.undos || 0) + 1; };
    return app;
}
{
    const app = fixture(), before = structuredClone([...app._meta]), timing = JSON.stringify(app._timeline);
    await app._clearAllGeneratedVideoLinks();
    assert.equal(asks.length, 1);
    assert.deepEqual(asks[0].message, {key:'confirm_clear_generated_video_links', clips:3, videos:6});
    for (const [id, meta] of before) {
        const actual = app._meta.get(id);
        assert.deepEqual(actual, Number(id) < 3 ? {...meta, generatedVideos:[], previewMode:'media'} : meta);
    }
    assert.equal(JSON.stringify(app._timeline), timing, 'no timeline shift or seek change');
    assert.equal(app.undos, 1); assert.equal(app.saves, 1);
    for (const key of ['editClosed','videoClosed','hoverStopped','panelUpdated','pickerUpdated','toolbarUpdated','previewUpdated','audioRestarted']) assert(app[key], key);
    const cleared = structuredClone([...app._meta]);
    await app.history.undo(); assert.deepEqual([...app._meta], before, 'one undo restores all links');
    await app.history.redo(); assert.deepEqual([...app._meta], cleared, 'redo clears all links again');
    await app._clearAllGeneratedVideoLinks(); assert.equal(asks.length, 1, 'empty project needs no confirmation or undo');
}
{
    const app = fixture(), before = structuredClone([...app._meta]);
    answer = false; await app._clearAllGeneratedVideoLinks();
    assert.deepEqual([...app._meta], before); assert(!app.history.canUndo); assert(!app.saves);
}
for (const change of [app => app._loadSeq++, app => app._destroyed = true]) {
    const app = fixture(), before = structuredClone([...app._meta]);
    answer = () => { change(app); return true; };
    await app._clearAllGeneratedVideoLinks();
    assert.deepEqual([...app._meta], before, 'stale confirmation cannot edit another project');
    assert(!app.history.canUndo);
}
{
    const app = fixture();
    answer = () => { app._meta.get('0').generatedVideos.push({file:'late-result.mp4'}); return true; };
    await app._clearAllGeneratedVideoLinks();
    assert.equal(app._meta.get('0').generatedVideos.length, 0, 're-read links after confirmation');
}
assert.match(source, /label: T\("clear_generated_video_links"\), icon: "close", danger: true,\s+disabled: !this\._clipsWithGeneratedVideoLinks\(\)\.length/);
assert.match(source, /fn: \(\) => void this\._clearAllGeneratedVideoLinks\(\)/);
function singleFixture() {
    const app = fixture();
    app._timeline.tracks.forEach(track => track.clips.forEach(clip => { clip.track = track; }));
    app._decorateClip = clip => assert.equal(app._meta.get(clip.id).generatedVideos.length, 0);
    return app;
}
{
    const app = singleFixture(), clip = app._timeline.tracks[0].clips[0];
    const before = structuredClone([...app._meta]);
    await app._clearClipGeneratedVideoLinks(clip);
    assert.deepEqual(asks[0].message, {key:'confirm_clear_clip_video_links', name:'0', videos:2});
    for (const [id, meta] of before) {
        assert.deepEqual(app._meta.get(id), id === '0' ? {...meta, generatedVideos:[], previewMode:'media'} : meta, 'only right-clicked director Clip changes');
    }
    assert(app.editClosed && app.panelUpdated && app.pickerUpdated && app.audioRestarted);
    assert(!app.videoClosed && !app.hoverStopped, 'other Clips keep their preview state');
    assert.equal(app.undos, 1); assert.equal(app.saves, 1);
    assert.equal(clip.startTime, 0); assert.equal(clip.duration, 5); assert.equal(app._timeline.currentTime, 4.25);
    const cleared = structuredClone([...app._meta]);
    await app.history.undo(); assert.deepEqual([...app._meta], before);
    await app.history.redo(); assert.deepEqual([...app._meta], cleared);
    await app._clearClipGeneratedVideoLinks(clip); assert.equal(asks.length, 1, 'empty Clip is a no-op');
}
for (const change of [
    () => false,
    app => { app._loadSeq++; return true; },
    app => { app._destroyed = true; return true; },
    (app, clip) => { clip.track.locked = true; return true; },
    (app, clip) => { clip.track.clips = []; return true; },
]) {
    const app = singleFixture(), clip = app._timeline.tracks[0].clips[0];
    const before = structuredClone([...app._meta]);
    answer = () => change(app, clip);
    await app._clearClipGeneratedVideoLinks(clip);
    assert.deepEqual([...app._meta], before, 'cancelled/stale/locked/removed target is untouched');
    assert(!app.history.canUndo && !app.saves);
}
{
    const app = singleFixture();
    for (const i of [1, 3, 4, 5]) await app._clearClipGeneratedVideoLinks(app._timeline.tracks[i].clips[0]);
    assert.equal(asks.length, 0, 'locked director and non-director Clips are rejected');
    assert(!app.saves);
}
assert.match(source, /label: T\("clear_clip_video_links"\), icon: "close", danger: true, disabled: !this\._clipGeneratedVideos\(m\)\.length/);
assert.match(source, /fn: \(\) => void this\._clearClipGeneratedVideoLinks\(clip\)/);
const translations = readFileSync(new URL('../js/i18n/timeline_editor.js', import.meta.url), 'utf8');
assert.equal((translations.match(/confirm_clear_generated_video_links:/g) || []).length, 3);
assert.equal((translations.match(/confirm_clear_clip_video_links:/g) || []).length, 3);
console.log('Clear generated links: all director clips, no media/audio/timing changes, confirmation, undo/redo, stale project and preview cleanup passed');

function unusedFixture() {
    const app = fixture();
    app._clearUnusedGeneratedVideoLinks = method('_clearUnusedGeneratedVideoLinks');
    app._decorateClip = () => {};
    app._meta.get('0').generatedVideos[0].enabled = false;
    app._meta.get('1').generatedVideos.forEach(video => video.enabled = false);
    app._meta.get('3').generatedVideos[0].enabled = false;
    return app;
}
{
    const app = unusedFixture(), before = structuredClone([...app._meta]);
    const timing = JSON.stringify(app._timeline);
    await app._clearUnusedGeneratedVideoLinks();
    assert.deepEqual(asks[0].message, {key:'confirm_clear_unused_video_links', clips:3, videos:4});
    for (const [id, meta] of before) {
        const videos = Number(id) < 3 ? meta.generatedVideos.filter(video => video.enabled !== false) : meta.generatedVideos;
        assert.deepEqual(app._meta.get(id), {...meta, generatedVideos: videos,
            previewMode: Number(id) < 3 && !videos.length ? 'media' : meta.previewMode});
    }
    assert.equal(JSON.stringify(app._timeline), timing);
    assert.equal(app.undos, 1); assert.equal(app.saves, 1);
    const after = structuredClone([...app._meta]);
    await app.history.undo(); assert.deepEqual([...app._meta], before);
    await app.history.redo(); assert.deepEqual([...app._meta], after);
    await app._clearUnusedGeneratedVideoLinks(); assert.equal(asks.length, 1, 'No unused links is a no-op');
}
for (const reply of [false, app => {app._loadSeq++; return true;}, app => {app._destroyed = true; return true;}]) {
    const app = unusedFixture(), before = structuredClone([...app._meta]);
    answer = typeof reply === 'function' ? () => reply(app) : reply;
    await app._clearUnusedGeneratedVideoLinks();
    assert.deepEqual([...app._meta], before);
    assert(!app.history.canUndo);
}
{
    const app = unusedFixture();
    answer = () => { app._meta.get('0').generatedVideos[0].enabled = true; return true; };
    await app._clearUnusedGeneratedVideoLinks();
    assert.equal(app._meta.get('0').generatedVideos.length, 2, 'Video re-enabled during confirmation is preserved');
}
assert.match(source, /fn: \(\) => void this\._clearUnusedGeneratedVideoLinks\(\)/);
assert.equal((translations.match(/confirm_clear_unused_video_links:/g) || []).length, 3);
console.log('Unused links: disabled-only cleanup, enabled/default links retained, locked directors, undo/redo, cancellation and stale state passed');

{
    const drafts = readFileSync(new URL('../js/editor/H3DraftVersions.js', import.meta.url), 'utf8');
    const Manager = new Function(drafts.slice(drafts.indexOf('export class ')).replace('export class ', 'return class '))();
    const app = fixture();
    app._h3DraftVersions = Object.assign(Object.create(Manager.prototype), {dialog: {open:false}});
    app._refreshKeyframeDrafts = () => {};
    app.globalActionsStatus = {setStatus(message) { this.message = message; }};
    app._projectResources = [{kind:'video', location:'input', file:'capricorncd-timeline/videos/same.mp4'}];
    app._projectVideos = [{file:'composition.mp4'}];
    app._meta.get('0').h3Drafts = [{id:'preview1', file:'sample.mp4'}];
    Object.assign(app._meta.get('1'), {generatedVideos:[], h3DraftRemoved:['older'],
        h3Drafts:[{id:'preview2', enabled:false, file:'sample2.mp4'}]});
    const before = structuredClone([...app._meta]);
    const clear = () => app._clearAllGeneratedVideoLinks({includeDrafts:true});
    answer = false;
    await clear();
    assert.deepEqual(asks[0].message, {key:'confirm_clear_generated_outputs', clips:3, videos:4, drafts:2});
    assert.deepEqual([...app._meta], before);
    answer = () => { app._openGen++; return true; };
    app._openGen = 1;
    await clear();
    assert.deepEqual([...app._meta], before);
    answer = () => { app._meta.get('2').h3Drafts = [{id:'just-finished'}]; return true; };
    await clear();
    assert.deepEqual([app.undos, app.saves], [1,1]);
    assert.deepEqual(app._meta.get('0').h3DraftRemoved, ['preview1']);
    assert.deepEqual(app._meta.get('1').h3DraftRemoved, ['older','preview2']);
    assert.deepEqual(app._meta.get('2').h3DraftRemoved, ['just-finished']);
    for (const [id, meta] of before) {
        const actual = app._meta.get(id);
        if (Number(id) >= 3) assert.deepEqual(actual, meta);
        else {
            assert.deepEqual(actual.h3Drafts, []);
            assert.deepEqual(actual.generatedVideos, []);
            assert.deepEqual(actual.genEditAudios, meta.genEditAudios);
            assert.deepEqual(actual.items, meta.items);
        }
    }
    assert.equal(app._projectResources[0].file, 'capricorncd-timeline/videos/same.mp4');
    assert.equal(app._projectVideos[0].file, 'composition.mp4');
    await clear();
    assert.equal(asks.length, 3);
    assert.equal(app.globalActionsStatus.message.key, 'no_generated_outputs');
    await app.history.undo();
    before[2][1].h3Drafts = [{id:'just-finished'}];
    assert.deepEqual([...app._meta], before);
}
