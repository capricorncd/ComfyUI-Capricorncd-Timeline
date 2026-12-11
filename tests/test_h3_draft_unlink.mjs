import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {TimelineHistory} from '../js/editor/TimelineHistory.js';
const source=readFileSync(new URL('../js/editor/H3DraftVersions.js',import.meta.url),'utf8');
let confirm;
const Manager=new Function('showCapConfirm', 'draftT', 'T', source.slice(source.indexOf('export class ')).replace('export class ','return class '))(
    (...args) => confirm(...args), (key, counts) => ({key, ...counts}), key => key);
const a={id:'a',track:{}}, b={id:'b',track:{}};
const shared={id:'shared',file:'preview.mp4',enabled:true};
const metas=new Map([[a,{h3Drafts:[{...shared},{id:'other',file:'other.mp4'}]}],[b,{h3Drafts:[{...shared}]}]]);
const before=structuredClone(metas.get(a));
let undo=0, saves=0, refresh=0;
const manager=Object.create(Manager.prototype);
manager.render=()=>{};
manager.editor={_findClipById:id=>[a,b].find(c=>c.id===id),_ensureClipMeta:c=>metas.get(c),
 _recordUndo:()=>undo++,_saveToWidgets:()=>saves++,_scheduleProgramPreview:()=>refresh++,
 _deletedH3DraftIds:new Set(),_requestH3DraftFiles:()=>{throw Error('Unlink must never call file API');}};
manager.unlink(a,['shared']);
assert.deepEqual(metas.get(a).h3Drafts.map(r=>r.id),['other']);
assert.deepEqual(metas.get(a).h3DraftRemoved,['shared']);
assert.deepEqual(metas.get(b).h3Drafts,[shared],'copied Clip retains its version');
assert.equal(manager.editor._deletedH3DraftIds.size,0);
assert.deepEqual([undo,saves,refresh],[1,1,1]);
manager.unlink(a,['shared']);assert.equal(undo,1);
a.track.locked=true;manager.unlink(a,['other']);assert.equal(undo,1);
a.track.locked=false;manager.unlink(a,['other']);assert.equal(metas.get(a).h3Drafts.length,0);
metas.set(a,before);assert.equal(metas.get(a).h3DraftRemoved,undefined,'undo snapshot has no unlink tombstone');
assert(source.includes('actions.append(hd, details, folder, unlink, remove)'));
assert(source.includes("const batch = document.createElement('cap-dropdown-button')"));
console.log('PASS: unlink retains shared files and other Clips, persists local exclusions, respects locks and supports undo.');

const audio = {id:'audio'};
const editor = manager.editor;
b.track.locked = true;
manager.dialog = {open:false};
manager.interval = {fps:24, start_frame:24, end_frame:48};
editor._timeline = {tracks:[{type:'image', clips:[a]}, {type:'image', clips:[b]}, {type:'audio', clips:[audio]}]};
editor._meta = new Map([
    [a.id, {...before, h3DraftRemoved:['prior'], generatedVideos:[{id:'final'}]}],
    [b.id, {h3Drafts:[{...shared, enabled:false, keyframe_segment:{fps:24, start_frame:0, end_frame:24}}]}],
    [audio.id, {h3Drafts:[{id:'untouched'}]}],
]);
const history = new TimelineHistory({
    capture: () => structuredClone(editor._meta),
    restore: snapshot => { editor._meta = snapshot; },
    onChange() {},
});
editor._recordUndo = () => history.record();
editor._loadSeq = 0;
const initial = structuredClone(editor._meta);
confirm = () => false;
await manager.unlinkAll();
confirm = () => { editor._loadSeq++; return true; };
await manager.unlinkAll();
assert.deepEqual(editor._meta, initial, 'cancel and project changes leave associations intact');
assert.equal(history.canUndo, false);

confirm = message => {
    assert.deepEqual(message, {key:'confirm_unlink_all_previews', clips:2, versions:3});
    editor._meta.get(a.id).h3Drafts.push({id:'late'});
    return true;
};
saves = refresh = 0;
await manager.unlinkAll();
const unlinked = structuredClone(editor._meta);
assert.deepEqual(unlinked.get(a.id), {h3Drafts:[], h3DraftRemoved:['prior','shared','other','late'], generatedVideos:[{id:'final'}]});
assert.deepEqual(unlinked.get(b.id), {h3Drafts:[], h3DraftRemoved:['shared']});
assert.deepEqual(unlinked.get(audio.id), initial.get(audio.id));
assert.equal(editor._deletedH3DraftIds.size, 0);
confirm = () => assert.fail('no linked previews to confirm');
await manager.unlinkAll();
assert.deepEqual([saves,refresh], [1,1]);
await history.undo();
initial.get(a.id).h3Drafts.push({id:'late'});
assert.deepEqual(editor._meta, initial, 'one undo restores every link, including the late sample');
assert.equal(history.canUndo, false);
await history.redo();
assert.deepEqual(editor._meta, unlinked);
const app = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
assert.match(app, /fn: \(\) => void this\._clearUnusedGeneratedVideoLinks\(\),\s*},\s*{\s*label: draftT\("unlink_all_previews"\)/);
console.log('PASS: timeline-wide preview unlink, menu placement, confirmation, project switch and single undo/redo.');
