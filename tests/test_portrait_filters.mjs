import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import {isVideoEffect} from '../js/editor/VideoEffects.js';
import { applyLutPixels, activePortraitFilters, FILTER_PRESETS, isLocalPreset, normalizePreset, filterAssetURL } from '../js/editor/PortraitFilters.js';
import {decodeClipTimingSecs} from '../js/timecode.js';
import {migrateContinuationSettings} from '../js/editor/ClipContinuation.js';
import {restoreH3ClipTiming} from '../js/editor/H3Timing.js';
const data=JSON.parse(await readFile(new URL('../js/filters/portrait.json',import.meta.url),'utf8'));
const original=[190,135,105,255,20,18,17,255,200,25,30,255];
const result=new Uint8ClampedArray(original);
applyLutPixels(result,data,'fair',0.7);
assert.ok(result[0]>original[0] && result[1]>original[1] && result[2]>original[2]);
assert.ok(result[0]-result[2]<original[0]-original[2], 'reduce yellow skin cast');
assert.ok(Math.abs(result[4]-original[4])<=1, 'preserve dark hair');
assert.ok(Math.abs(result[8]-original[8])<=2, 'preserve red jersey');
const unchanged=new Uint8ClampedArray(original);applyLutPixels(unchanged,data,'fair',0);
assert.deepEqual([...unchanged],original);
const tracks=[{id:'top',type:'filter',visible:true,clips:[{id:'a',startTime:1,endTime:2}]},
    {id:'bottom',type:'filter',visible:true,clips:[{id:'b',startTime:0,endTime:3}]}];
const meta=new Map([['a',{filterPreset:'fair',filterStrength:0.7}],['b',{filterPreset:'natural',filterStrength:1}]]);
assert.deepEqual(activePortraitFilters(tracks,meta,1),[{preset:'natural',strength:1},{preset:'fair',strength:0.7}]);
assert.equal(activePortraitFilters(tracks,meta,2).length,1);
tracks[1].visible=false;meta.get('a').disabled=true;
assert.equal(activePortraitFilters(tracks,meta,1).length,0);
const effectTrack = {type:'filter', visible:true, clips:[{id:'zoom',startTime:3,duration:2,endTime:5}]};
const effectMeta = new Map([['zoom', {filterPreset:'fx-push',filterStrength:.5}]]);
assert.deepEqual(activePortraitFilters([effectTrack],effectMeta,3.25),
    [{preset:'fx-push',strength:.5,elapsed:.25,duration:2}]);
assert.deepEqual(activePortraitFilters([effectTrack],effectMeta,5),[]);
effectMeta.get('zoom').filterStrength = 0;
assert.deepEqual(activePortraitFilters([effectTrack],effectMeta,4),[]);
const source=await readFile(new URL('../js/CapTimelineEditorApp.js',import.meta.url),'utf8');
function method(name, async=false){
    const start=source.indexOf(`    ${async?'async ':''}${name}(`);
    return new Function('decodeClipTimingSecs','migrateContinuationSettings','restoreH3ClipTiming','T','uid','FILTER_PRESETS','isLocalPreset','normalizePreset','isSubtitleTrackType','activePortraitFilters','isVideoEffect',
        `return ({${source.slice(start,source.indexOf('\n    }',start)+6)}}).${name}`)(decodeClipTimingSecs,migrateContinuationSettings,restoreH3ClipTiming,key=>key,()=> 'filter-id',FILTER_PRESETS,isLocalPreset,normalizePreset,t=>t==='subtitle',activePortraitFilters,isVideoEffect);
}
{
    const bottom={type:'director'}, upper={type:'media'}, caption={type:'subtitle'};
    const filter={type:'filter',visible:true,clips:[{id:'f',startTime:0,endTime:1}]};
    const timeline={tracks:[upper,filter,caption,bottom]};
    const editor={_timeline:timeline,_meta:new Map([['f',{filterPreset:'fair',filterStrength:1}]]),
        getFps:()=>24,_availableFilterTrack:()=>filter,_subtitleLayersAt:()=>[{kind:'subtitle'}],
        _collectPreviewLayers:()=>[bottom,upper].map(track=>({kind:track.type,clip:{track}}))};
    const layers=method('_collectProgramLayers');
    assert.deepEqual(layers.call(editor,0).map(l=>l.kind),['director','subtitle','filter','media']);
    assert.deepEqual(layers.call(editor,1).map(l=>l.kind),['director','subtitle','media']);
    assert.deepEqual(layers.call(editor,1,{preset:'bright',strength:1}).map(l=>l.kind),['director','subtitle','filter','media']);
    timeline.tracks=[upper,caption,bottom,filter];
    assert.deepEqual(layers.call(editor,0).map(l=>l.kind),['director','subtitle','media']);
}
const saved={id:'filter-id',type:'filter',name:'White skin',start_ms:500,duration_ms:1000,filter_preset:'bright',filter_strength:0.25,enabled:false};
const rows=method('_clipsFromProjectTracks').call({_jsonClipMediaRows:()=>[]},{tracks:[{type:'filter',clips:[saved]}]},24);
const loadedMeta=new Map(), track={id:'track',type:'filter'};
let loadedClip;
const app={_meta:loadedMeta,_resolveTrackForClip:()=>track,getFps:()=>24,
    _loadFilterCatalog(){},
    _resolveFilterClipName:method('_resolveFilterClipName'),_filterName:method('_filterName'),
    _addRestoredClip(t,c){loadedClip={...c,track:t};return loadedClip;},_decorateClip(){}};
await method('_addClipFromJson',true).call(app,rows[0]);
assert.equal(loadedClip.startTime,0.5);assert.equal(loadedClip.duration,1);
assert.equal(loadedMeta.get('filter-id').filterPreset,'bright');assert.equal(loadedMeta.get('filter-id').filterStrength,0.25);
assert.equal(loadedMeta.get('filter-id').disabled,true);
const imported = 'local-123-' + 'a'.repeat(32);
await method('_addClipFromJson',true).call(app,{...rows[0],filter_preset:imported.replace('local-', 'xx-')});
assert.equal(method('_ensureClipMeta').call(app,loadedClip).filterPreset,imported);
{
    const label = {};
    loadedClip.el = {querySelector: () => label};
    app._localFilters = new Map([[imported,{name:'深沉·冷调'}]]);
    for (const name of ['Filter #123','滤镜 #123','フィルター #123']) {
        loadedClip.name = name;
        app._resolveFilterClipName(loadedClip);
        assert.equal(loadedClip.name, '深沉·冷调');
        assert.equal(label.textContent, loadedClip.name);
    }
    const row = app._localFilters.get(imported);
    row.spatial = {sharpen: 1, grain: 0};
    app._resolveFilterClipName(loadedClip);
    assert.equal(label.textContent, '深沉·冷调 · filter_sharpen');
    row.spatial = {grain: 0.08};
    row.regions = ['skin', 'lips', 'background'];
    assert.equal(app._filterName(imported), '深沉·冷调 · filter_grain · filter_skin · filter_lips · filter_background');
    assert.equal(app._filterName('sharpen'), 'filter_sharpen');
    loadedClip.name = '我的片头';
    app._resolveFilterClipName(loadedClip);
    assert.equal(loadedClip.name, '我的片头');
}
assert.ok(filterAssetURL(imported,'rgb').pathname.endsWith('/local/'+imported+'.rgb'));
assert.throws(()=>filterAssetURL('../private','rgb'));
console.log('Portrait color, strength, visibility, stacking and boundaries passed');
