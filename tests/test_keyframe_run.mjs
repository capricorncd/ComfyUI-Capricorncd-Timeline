import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source = readFileSync(new URL('../js/editor/KeyframeRun.js', import.meta.url), 'utf8');
const {parseIntervalSelection, keyframeIntervals, addKeyframeVideo, selectedKeyframeRun, intervalPreviewParts, confirmKeyframeRun} = new Function('makeT', 'referenceTimeline', source.replace(/^import .*;\r?\n/gm, '').replaceAll('export ', '') + '\nreturn {parseIntervalSelection, keyframeIntervals, addKeyframeVideo, selectedKeyframeRun, intervalPreviewParts, confirmKeyframeRun};')(() => () => '', editor => editor.refs);
const selected = parseIntervalSelection('1,3,5-90', 100);
assert(selected.has(90)); assert(!selected.has(91)); assert(!selected.has(2)); assert.equal(selected.size, 88);
assert.equal(parseIntervalSelection('', 10), null);
assert.deepEqual([...parseIntervalSelection('1，3-5', 10)], [1,3,4,5]);
for (const value of ['0', '5-3', '1,,2', '1.5', 'abc']) assert.throws(() => parseIntervalSelection(value, 100));
assert.equal(parseIntervalSelection('5-9000000000', 90).size, 86);
const intervals = keyframeIntervals(25, 24, [{time: 0, description: 'one'}, {time: 5, description: 'two'}, {time: 25, description: 'end'}]);
assert.deepEqual(intervals.map(row => [row.start_frame, row.end_frame]), [[0,120], [120,600]]);
const segment = {start_frame: 120, end_frame: 360, fps: 24, output_fps: 48, trim_frames: 44, raw_frames: 554};
const video = {keyframe_segment: segment};
let rows = addKeyframeVideo([{file: 'first.mp4', enabled: true, edit_start_sec: 0, trim_out_sec: 5}], video, 'second.mp4', 'id');
assert.equal(rows[0].edit_start_sec, 5); assert.equal(rows[0].trim_out_sec - rows[0].trim_in_sec, 10);
assert.equal(rows[1].enabled, true, 'adjacent segments remain enabled');
assert.equal(addKeyframeVideo(rows, video, 'second.mp4', 'id2'), rows, 'replayed completion does not reset trims');
rows = addKeyframeVideo(rows, video, 'replacement.mp4', 'id3');
assert.equal(rows[1].enabled, false, 'rerunning an interval disables the overlapping previous take');
assert.equal(rows[2].enabled, true);
console.log('Keyframe ranges include both endpoints; intervals, alignment, trims and replay passed.');

const clip={id:'selected-clip',startTime:20,duration:12,track:{locked:false}};
const points=[{time:0,description:'first'},{time:4,description:'middle'},{time:9,description:'last'}];
let target={clip,local:true,start:0,rate:1};
const meta={agent:'MiniMaxH3'};
const editor={getFps:()=>24,_ensureClipMeta:()=>meta,_directorKeyframes:{
    selectedTarget:()=>target,target:()=>target,points:()=>points,selection:{point:points[1]}}};
let request=selectedKeyframeRun(editor);
assert.equal(request.action,'normal');
assert.equal(request.keyframe_runs.length,1);
assert.equal(request.keyframe_runs[0].clip_start_ms,20000);
assert.deepEqual(request.keyframe_runs[0].intervals,[{start_frame:96,end_frame:216,prompt:'middle',generation:{useAudioTrackAudio:false,autoPrompt:false,saveLatent:false,referencePrevious:false,seed:-1}}]);
editor._directorKeyframes.selection.point=points[2];
assert.equal(selectedKeyframeRun(editor).keyframe_runs[0].intervals[0].end_frame,288);
clip.track.locked=true; assert.equal(selectedKeyframeRun(editor),null); clip.track.locked=false;
meta.agent='other'; assert.equal(selectedKeyframeRun(editor),null); meta.agent='MiniMaxH3';
target=null; assert.equal(selectedKeyframeRun(editor),null);
target={clip,local:false,start:10,rate:2,media:{id:'source'}};
points.splice(0,points.length,{time:10,description:'first'},{time:18,description:'middle'},{time:28,description:'last'});
editor._directorKeyframes.selection.point=points[1];
request=selectedKeyframeRun(editor);
assert.deepEqual(request.keyframe_runs[0].intervals,[{start_frame:96,end_frame:216,prompt:'middle',generation:{useAudioTrackAudio:false,autoPrompt:false,saveLatent:false,referencePrevious:false,seed:-1}}]);
assert.deepEqual(request.keyframe_runs[0].reference,{id:'source',start:10,rate:2});
{
    const savedPoints = editor._directorKeyframes.points;
    for (const marks of [[], [{time: 8}, {time: 34}]]) {
        editor._directorKeyframes.points = () => marks;
        assert.deepEqual(await confirmKeyframeRun(editor, [clip]), {},
            'Empty and out-of-window reference markers queue the whole Clip without a dialog');
    }
    editor._directorKeyframes.points = savedPoints;
    assert.deepEqual(keyframeIntervals(2, 24, [{time: 1}]).map(row => row.start_frame), [0, 24]);
    assert.deepEqual(keyframeIntervals(2, 24, [{time: 0}]).map(row => row.start_frame), [0]);
}
const appSource=readFileSync(new URL('../js/CapTimelineEditorApp.js',import.meta.url),'utf8');
const start=appSource.indexOf('    async _runSelectedKeyframeDownstream(');
const runSelected=new Function('selectedKeyframeRun','return ({'+appSource.slice(start,appSource.indexOf('\n    }',start)+6)+'})._runSelectedKeyframeDownstream;')(selectedKeyframeRun);
let queued;
editor._hasH3VideoGeneratorDownstream=()=>true;
editor._runAllActiveClipsDownstream=options=>{queued=options;return true;};
assert.equal(await runSelected.call(editor),true);
assert.deepEqual(queued.clips,[clip]);
assert.deepEqual(queued.h3Generation,request);
assert.equal(await runSelected.call(editor, 'draft'), true);
assert.deepEqual(queued.clips, [clip]);
assert.deepEqual(queued.h3Generation, {...request, action: 'draft'});
assert.equal(request.action, 'normal');
console.log('Selected keyframe runs only its interval, maps source rate, closes at Clip end and respects selection/lock/model guards');

const captured = {target, point:points[1]};
editor._directorKeyframes.selection = null;
assert.deepEqual(selectedKeyframeRun(editor,captured), request, 'dialog keeps its own keyframe after selection clears');
editor.node = {};
editor._confirmRelatedClipRun = async () => null;
editor._validateClipRunDurations = async () => true;
editor._aiOptimizeKeyframe = captured;
editor._queueClipsDownstream = (clips, preview, generation) => ({clips,preview,generation});
const method = name => {
    const start = appSource.indexOf(`    async ${name}(`);
    return new Function('selectedKeyframeRun','isDirectorTrackType','showCapAlert','draftT',
        `return ({${appSource.slice(start,appSource.indexOf('\n    }',start)+6)}}).${name}`)(
        selectedKeyframeRun,()=>true,()=>{},()=> '');
};
const preview = {};
const normal = await method('_runClipDownstream').call(editor,clip,preview);
assert.deepEqual(normal.clips,[clip]);
assert.deepEqual(normal.generation,request);
assert.deepEqual(preview.clipIds,[String(clip.id)]);
const draft = await method('_runH3Stage').call(editor,clip,'draft',captured);
assert.deepEqual(draft.generation,{...request,action:'draft'});
clip.track.locked = true;
assert.equal(await method('_runClipDownstream').call(editor,clip,preview),undefined);
console.log('Keyframe prompt dialog: captured interval used for normal/draft runs, preview association and lock guard passed');

// Cross-Clip continuation must choose the last interval, never an earlier take.
const prev={id:'previous',startTime:0,endTime:20,duration:20};
clip.track.clips=[prev,clip];
const lastSegment={fps:24,start_frame:240,end_frame:480};
const prevMeta={generatedVideos:[{file:'first.mp4',keyframe_segment:{fps:24,end_frame:240}},
    {file:'last-disabled.mp4',enabled:false,keyframe_segment:lastSegment},
    {file:'last.mp4',keyframe_segment:lastSegment}]};
points[0].generation={referencePrevious:true,saveLatent:true,seed:123};
clip.track.locked=false;
editor._directorKeyframes.selection={point:points[0]};
editor._directorKeyframes.selectedTarget=()=>target;
editor._ensureClipMeta=c=>c===prev?prevMeta:meta;
meta.saveLatent=false; meta.seed=999;
let firstRun=selectedKeyframeRun(editor).keyframe_runs[0].intervals[0];
assert.equal(firstRun.previous_output_video,'last.mp4');
assert.equal(firstRun.generation.saveLatent,true);
assert.equal(firstRun.generation.seed,123);
assert.equal(meta.seed,999);
prevMeta.generatedVideos.pop();
assert.equal(selectedKeyframeRun(editor).keyframe_runs[0].intervals[0].previous_output_video,undefined);
console.log('Independent keyframe settings and previous Clip final interval selection passed.');

const settingsStart=appSource.indexOf('    _generationSettingsMeta(create = false) {');
const settingsMethod=new Function('return ({'+appSource.slice(settingsStart,appSource.indexOf('\n    }',settingsStart)+6)+'})._generationSettingsMeta;')();
editor._selClip=clip;
assert.equal(settingsMethod.call(editor,true),points[0].generation);
settingsMethod.call(editor,true).autoPrompt=true;
assert.equal(meta.autoPrompt,undefined);
editor._directorKeyframes.selectedTarget=()=>null;
assert.equal(settingsMethod.call(editor,true),meta);
console.log('Settings editing switches between independent keyframe and Clip owners.');

{
    const sources = {trim: {video_trim:{source_id:'raw', start:10, duration:20, rate:2}},
        raw: {file:'original.mp4', location:'input'}};
    const app = {
        _findMediaById: id => sources[id], _mediaStatus: new Map(), _ensureClipMeta: () => ({}),
        _assetFileUrl: (file, kind, location) => location + '/' + file, _outputVideoUrl: file => 'output/' + file,
        refs:{videos:[]}, _clipGeneratedVideos: () => [], _draftPreviewVideos: () => [],
        _genEffectiveDurationSec: row => row.trim_out_sec == null ? null : (row.trim_out_sec - row.trim_in_sec) / (row.playback_rate || 1),
    };
    const interval = {start_frame:24, end_frame:96};
    const parts = reference => intervalPreviewParts(app, clip, {fps:24, reference}, interval);
    assert.deepEqual(parts({id:'trim', start:12, rate:2}), [{url:'input/original.mp4', start:14, end:20, rate:2}]);
    assert.deepEqual(parts(), [], 'interval with no footage');
    app.refs.videos = [{file:'ignored.mp4', enabled:false}, {file:'virtual.mp4', media_id:'trim'}];
    assert.deepEqual(parts(), [{url:'input/original.mp4', start:12, end:18, rate:2}]);
    app.refs.videos = [{file:'ref.mp4', location:'input', edit_start_sec:2, playback_rate:2, trim_in_sec:10, trim_out_sec:12}];
    app._clipGeneratedVideos = () => [{file:'generated.mp4', trim_in_sec:3, trim_out_sec:5}];
    app._draftPreviewVideos = () => [{file:'draft.mp4', trim_in_sec:5, trim_out_sec:9}];
    assert.deepEqual(parts(), [
        {url:'output/generated.mp4', start:4, end:5, rate:1},
        {url:'input/ref.mp4', start:10, end:12, rate:2},
        {url:'output/draft.mp4', start:8, end:9, rate:1},
    ], 'switch sources at their Clip-local boundaries and skip disabled or covered footage');
}
