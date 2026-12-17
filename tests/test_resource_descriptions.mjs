import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {assetMentionRanges, stripPromptComments} from '../js/prompt_text.js';

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
function method(name) {
    const start = source.indexOf('    ' + name + '(');
    assert(start >= 0);
    return new Function('assetMentionRanges', 'normalizePromptIncludes',
        'return ({' + source.slice(start, source.indexOf('\n    }', start) + 6) + '}).' + name)(assetMentionRanges, v => v);
}

const clip = {id:'clip', track:{type:'image'}, duration:3};
const assets = [
    {id:'a', name:'若曦', kind:'image', file:'a.png', setting_description:'白衣'},
    {id:'b', name:'若曦 2', kind:'image', file:'b.png'},
    {id:'v', name:'动作', kind:'video', file:'dance.mp4'},
    {id:'m', name:'音乐', kind:'audio', file:'song.wav'},
    {id:'old', name:'旧图', kind:'image', file:'old.png'},
];
const meta = {prompt:'  // <ff>@若曦.\n<eF>@若曦 2. @动作.\n// @动作.', promptIncludes:['clip'],
    items:[assets[4], {...assets[2], enabled:false}], promptMediaIds:['old']};
let undos = 0, saves = 0;
const app = {
    _ensureClipMeta: () => meta, _findClipById: () => clip, _clipItems: m => m.items,
    _promptManagerValue: () => meta.prompt, _promptMentionAssets: () => assets,
    _readSettingPrompt: key => key === 'prepend_prompt' ? '@音乐.' : '',
    _stripPromptComments: stripPromptComments, _recordUndo: () => undos++, _saveToWidgets: () => saves++,
    _directorKeyframes: {target: () => ({start:0,duration:3}), points: () => [
        {time:1,description:'@若曦.'}, {time:3,description:'@旧图.'},
    ]},
};
const refs = all => method('_promptReferenceAssets').call(app, clip, all).map(a => [a.id, a.enabled, a.commented]);
assert.deepEqual(refs(false), [['v',false,false],['m',true,false],['a',false,true],['b',true,false]]);
assert.deepEqual(refs(true), [['v',false,false],['m',true,false],['a',true,false],['b',true,false]]);
app._aiOptimizeKeyframe = {target:{clip,start:0,duration:3}};
assert.deepEqual(refs(true), [['v',false,false],['m',true,false],['a',true,false],['b',true,false]]);
app._aiOptimizeKeyframe = null;
assert.equal(meta.items[1].enabled, false);
meta.usePrependPrompt = false;
meta.prompt = '// @若曦.\n<FF>@若曦.\n// @若曦.';
assert.deepEqual(refs(false), [['a',true,false]]);
const drop = method('_mentionDroppedMedia').bind(app, meta);
const original = meta.prompt;
drop(assets[0]);
assert.equal(meta.prompt, original);
meta.prompt = '// @若曦.';
drop(assets[0]);
assert.equal(meta.prompt, '// @若曦.\n@若曦');
const point = {description:'转身'};
method('_mentionDroppedMedia').call(app, meta, assets[2], point);
assert.equal(point.description, '转身\n@动作');
assert.equal(meta.prompt, '// @若曦.\n@若曦');
meta.prompt = 'text only';
assert.deepEqual(refs(false), []);
assert.deepEqual(meta.items.map(row => row.id), ['old','v']);
app._aiResourceMedia = {clip, item: assets[0], media:assets[0]};
app.aiResourceDescription = {value:'红衣'};
app._getMediaMeta = () => ({prompt:'keep'});
app._writeMediaMeta = (kind, file, data) => {
    assert.equal(data.prompt, 'keep');
    assert.equal(file, 'a.png');
    assets[0].setting_description = data.settingDescription;
};
app._refreshFinalPromptDisplay = () => {};
const save = method('_saveAiResourceDescription').bind(app);
save();
save();
app.aiResourceDescription.value = '红衣长发';
save();
clip.track.locked = true;
app.aiResourceDescription.value = 'ignored';
save();
assert.deepEqual([undos, saves, assets[0].setting_description, meta.prompt], [1, 2, '红衣长发', 'text only']);
console.log('PASS: mention-only resources, comments, manual disable, drag and description autosave');
