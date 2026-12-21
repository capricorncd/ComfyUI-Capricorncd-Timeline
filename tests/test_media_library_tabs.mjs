import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../js/CapTimelineEditorApp.js',import.meta.url),'utf8');
function method(name){
    const start=source.indexOf(`    ${name}(`);
    return new Function('return ({'+source.slice(start,source.indexOf('\n    }',start)+6)+'}).'+name)();
}
const app={_mediaTab:'all', _mediaSearch:'', _imgFiles:['scene/hero.png'],_videoFiles:['action.mp4'],_audioFiles:['voice.wav'],
    _projectResources:[{kind:'image',file:'scene/hero.png',name:'若曦'},{kind:'image',file:'scene/hero.png',name:'Duplicate'}],
    _mediaBatchKey:method('_mediaBatchKey'),_defaultMediaName:method('_defaultMediaName')};
app._matchesMediaTab=method('_matchesMediaTab');
app._filterMediaFiles=(files,kind)=>app._matchesMediaTab(kind) ? files : [];
const visible=method('_visibleMediaEntries');
assert.deepEqual(visible.call(app).map(row=>row.kind),['image','video','audio']);
for (const [query, names] of [['若曦',['若曦']], [' HERO.PnG ',['若曦']], ['scene',[]], ['Duplicate',[]], ['MP4',['action']]]) {
    app._mediaSearch=query;
    assert.deepEqual(visible.call(app).map(row=>row.name),names,query);
}
app._mediaTab='image';
assert.deepEqual(visible.call(app),[], 'search respects active media group');
app._mediaSearch='';
for(const kind of ['image','video','audio']){
    app._mediaTab=kind;
    assert.deepEqual(visible.call(app).map(row=>row.kind),[kind]);
}
assert(source.includes('this._mediaTab = "all"'));
assert(source.includes('this._mediaTab !== "all" && lastKind'));
console.log('Media library tabs: default All and separate image/video/audio filtering passed');
