import { assetMentionRanges as ranges, NEXT_MENTION, stripPromptComments } from "../js/prompt_text.js";
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
const normalizePromptIncludes = new Function('DEFAULT_PROMPT_INCLUDES',
    source.slice(source.indexOf('function normalizePromptIncludes('), source.indexOf('function promptIncludesFromClipJson('))
    + 'return normalizePromptIncludes;')(['clip']);
assert.deepEqual(normalizePromptIncludes(['resource', 'clip']), ['clip']);
assert.deepEqual(normalizePromptIncludes(['media']), []);
const method = name => {
    const start = source.indexOf(`    ${name}(`);
    assert(start >= 0, name);
    return new Function('assetMentionRanges', 'NEXT_MENTION', 'stripPromptComments', 'SETTING_PROMPT_KEYS', 'normalizePromptIncludes', 'setRichPromptValue',
        source.slice(source.indexOf("function languageParts("), source.indexOf("const MEDIA_ASSET_TYPES")) + `return ({${source.slice(start, source.indexOf('\n    }', start) + 6)}}).${name}`)(
        ranges, NEXT_MENTION, stripPromptComments, ['prepend_prompt', 'append_prompt'], normalizePromptIncludes, (input, text) => { input.value = text; });
};
const clip = { id: 'managed' }, other = { id: 'sidebar' };
const meta = { prompt: 'Action\n// hidden action', promptIncludes: ['resource', 'clip'], items: [
    { id: 'a', enabled: true }, { id: 'b', enabled: false }, { id: 'c', useMediaPrompt: false },
] };
const settings = { prepend_prompt: 'Style\n// hidden style', append_prompt: 'Sound\n// hidden sound' };
const app = {
    _aiOptimizeClipId: clip.id, _selClip: other, _aiOptimizeSrc: 'clip',
    _findClipById: id => id === clip.id ? clip : null,
    _ensureClipMeta: target => target === clip ? meta : { prompt: 'Other Clip', items: [] },
    _clipItems: meta => meta.items,
    _projectResources: [
        {id: 'a', kind: 'image', name: '若曦', setting_description: '黑发。\n// hidden asset\n白衣。'},
        {id: 'b', kind: 'image', name: '禁用', setting_description: 'hidden'},
        {id: 'c', kind: 'image', name: '不使用', setting_description: 'hidden'},
        {id: 'd', kind: 'image', name: '若曦 A', setting_description: '短发。'},
        {id: 'e', kind: 'video', name: '舞蹈', setting_description: 'video'},
        {id: 'f', kind: 'image', file: 'refs/背景(2).png', generation_prompt: 'ignore', setting_description: '球场。'},
    ],
    _readSettingPrompt: key => settings[key], aiSrcText: { classList: { remove() {} } }, promptInput: {},
    aiSourceEditor: {}, aiResourcePane: {}, _clearAiResourcePreview() {}, _setAiOptimizeBusy() {},
    _recordUndo() { throw Error('readonly tab must not create undo entries'); },
};
for (const name of ['_stripPromptComments', '_composeFinalPrompt', '_refreshFinalPromptDisplay',
    '_promptManagerValue', '_writePromptManagerValue', '_onPromptManagerSourceInput',
    '_setAiOptimizeSrcTab', '_fillAiOptimizeSrc']) app[name] = method(name);

app._setAiOptimizeSrcTab('final');
assert.equal(app._aiOptimizeSrc, 'final');
assert.equal(app.aiSrcText.readOnly, true);
assert.equal(app.aiSourceEditor.hidden, false);
assert.equal(app.aiResourcePane.hidden, true);
assert.equal(app.aiSrcText.value, 'Style\n\nAction\n\nSound', 'unmentioned media never adds a block');
assert(!app.aiSrcText.value.includes('Other Clip'), 'use managed Clip, not unrelated sidebar selection');
assert.equal(app._writePromptManagerValue('final', 'corrupted'), false);
app.aiSrcText.value = 'accidental input';
app._onPromptManagerSourceInput();
assert.equal(meta.prompt, 'Action\n// hidden action');
app._fillAiOptimizeSrc();

const marked = {...meta, clipRole: 'first_last', prompt: '<FF>@若曦. <eF>@背景(2).png.'};
assert.equal(app._composeFinalPrompt(clip, marked), 'Style\n\n@若曦. @背景(2).png.\n\nSound');
assert.equal(marked.prompt, '<FF>@若曦. <eF>@背景(2).png.');
assert.equal(app._composeFinalPrompt(clip, {...marked, clipRole: 'multi_ref'}), 'Style\n\n' + marked.prompt + '\n\nSound');
const video = {...marked, agent: 'Bernini', prompt: '<sV> @原片 <RV>@舞蹈 <Ff>　@若曦 <ef>  @背景(2).png'};
assert.equal(app._composeFinalPrompt(clip, video), 'Style\n\n@原片 @舞蹈 @若曦 @背景(2).png\n\nSound');
assert.equal(app._composeFinalPrompt(clip, {...video, agent: 'MiniMaxH3'}),
    'Style\n\n<sV> @原片 <RV>@舞蹈 @若曦 @背景(2).png\n\nSound');

const raw = 'subject_definitions:\n<Subject 1>: @若曦.\n- <Subject 2>：@若曦 A、@背景(2).png。\n'
    + '<Subject 3>: @禁用 @不使用 @舞蹈 @未找到\n<Subject 4>: @若曦 A. 短发。\nsummary: @若曦';
meta.prompt = raw;
app._refreshFinalPromptDisplay();
assert.equal(app.aiSrcText.value, 'Style\n\n' + raw + '\n\nSound');
assert.equal(app._promptManagerValue('clip', clip), raw);
const mixed = '<Subject 1>: @若曦.<d> aaa bb cccc。 @若曦 A. @背景(2).png.<D> 镜头。\nsummary: @若曦.<d>';
const explicit = '<Subject 1>: @若曦.黑发。 白衣。 aaa bb cccc。 @若曦 A. @背景(2).png.球场。 镜头。\nsummary: @若曦.黑发。 白衣。';
for (const promptIncludes of [['clip'], ['clip', 'resource'], ['media', 'clip']]) {
    const input = {...meta, prompt: mixed, promptIncludes};
    assert.equal(app._composeFinalPrompt(clip, input), 'Style\n\n' + explicit + '\n\nSound');
    assert.equal(input.prompt, mixed);
}
const multilang = {id:'lang', name:'Hero', setting_description:'[lang:ja] 主人公\n[lang::en] Hero\nin blue\n[lang:en] Second'};
app._projectResources.push(multilang);
assert.equal(app._composeFinalPrompt(clip, {...meta, prompt:'@Hero <desc> <DESC:EN> <desc:fr> <d>Hi <desc:en></d>'}),
    'Style\n\n@Hero 主人公 Hero in blue 主人公 <d>Hi <desc:en></d>\n\nSound');
app._projectResources.pop();
const prose = '@若曦 走到 @若曦 A 身旁，<d>，<D> @舞蹈 <d>\n<d> @若曦<d> @未知 <d>\n@若曦 说 <d>[Chinese]你好</d>';
assert.equal(app._composeFinalPrompt(clip, {...meta, prompt: prose, agent: 'Bernini', promptIncludes: ['clip']}),
    'Style\n\n@若曦 走到 @若曦 A 身旁，短发。，短发。 @舞蹈 video\n<d> @若曦 黑发。 白衣。 @未知 <d>\n@若曦 说 <d>[Chinese]你好</d>\n\nSound');
const spoken = '@若曦 <d> 说 <d>[Chinese]你好\n@若曦 A，早上好</d>。@舞蹈 <D>';
assert.equal(app._composeFinalPrompt(clip, {...meta, prompt: spoken}),
    'Style\n\n@若曦 黑发。 白衣。 说 <d>[Chinese]你好\n@若曦 A，早上好</d>。@舞蹈 video\n\nSound');
const repeated = '<Subject 2>: @若曦. 左边 @若曦. 右边';
assert.equal(app._composeFinalPrompt(clip, {...meta, prompt: '@不使用 <d> @禁用 <d>'}),
    'Style\n\n@不使用 hidden @禁用 <d>\n\nSound', 'only enabled assets supply descriptions');
assert.equal(app._composeFinalPrompt(clip, {...meta, prompt: repeated}),
    'Style\n\n' + repeated + '\n\nSound');
const exact = '<Subject 3>: @若曦<D> <描述> <description> <desc> <d>[Chinese]你好</d> @不存在.<d>';
assert.equal(app._composeFinalPrompt(clip, {...meta, prompt: exact, promptIncludes: ['clip']}),
    'Style\n\n<Subject 3>: @若曦 黑发。 白衣。 <描述> <description> 黑发。 白衣。 <d>[Chinese]你好</d> @不存在.<d>\n\nSound');
app._projectResources[0].setting_description = '新描述';
assert.equal(app._promptManagerValue('final', clip), 'Style\n\n' + raw + '\n\nSound');
meta.prompt = '@若曦 <d>';
assert.equal(app._promptManagerValue('final', clip), 'Style\n\n@若曦 新描述\n\nSound');
meta.promptIncludes = ['clip'];
meta.prompt = 'Action\n// hidden action';
meta.usePrependPrompt = false;
app._refreshFinalPromptDisplay();
assert.equal(app.aiSrcText.value, 'Action\n\nSound', 'include changes refresh full prompt');
meta.useAppendPrompt = false; meta.prompt = 'Latest generated action';
app._refreshFinalPromptDisplay();
assert.equal(app.aiSrcText.value, 'Latest generated action', 'AI result updates readonly display');
meta.promptIncludes = [];
app._refreshFinalPromptDisplay();
assert.equal(app.aiSrcText.value, '', 'nothing selected yields empty final text');
app._setAiOptimizeSrcTab('clip');
assert.equal(app.aiSrcText.readOnly, false);
assert.equal(app.aiSrcText.value, 'Latest generated action', 'switching back does not overwrite Clip prompt');
app._setAiOptimizeSrcTab('append_prompt');
assert.equal(app.aiSrcText.readOnly, false);
assert.equal(app.aiSrcText.value, settings.append_prompt);
const tabs = [...source.matchAll(/data-source-tab="([^"]+)"/g)].map(match => match[1]);
assert.deepEqual(tabs, ['clip', 'resource', 'prepend_prompt', 'append_prompt', 'final']);
const translations = readFileSync(new URL('../js/i18n/timeline_editor.js', import.meta.url), 'utf8');
assert.equal((translations.match(/full_prompt_tab:/g) || []).length, 3);
console.log('Full prompt tab: order, readonly, same composition, comments, include refresh and source isolation passed');

clip.track = {locked:false};
const point = {description:'Keyframe action'};
const target = {clip};
app._aiOptimizeKeyframe = {target, point};
meta.promptIncludes = ['clip', 'resource'];
point.description = '<Subject 1>: @若曦. <d>';
assert.equal(app._promptManagerValue('final', clip), '<Subject 1>: @若曦. 新描述');
assert.equal(app._promptManagerValue('clip', clip), '<Subject 1>: @若曦. <d>');
point.description = 'Keyframe action';
meta.promptIncludes = ['clip'];
assert.equal(app._promptManagerValue('clip', clip), 'Keyframe action');
assert.equal(app._promptManagerValue('final', clip), 'Keyframe action');
let keyframeSaves = 0;
app._directorKeyframes = {
    save(savedTarget) {assert.equal(savedTarget, target); keyframeSaves++;}, refreshPanel() {},
};
assert(app._writePromptManagerValue('clip', 'Updated keyframe', {recordUndo:false}));
assert.equal(point.description, 'Updated keyframe');
assert.equal(meta.prompt, 'Latest generated action', 'keyframe edits preserve Clip prompt');
assert.equal(keyframeSaves, 1);
clip.track.locked = true;
assert.equal(app._writePromptManagerValue('clip', 'Locked edit'), false);
assert.equal(point.description, 'Updated keyframe');
app._aiOptimizeKeyframe = null;
assert.equal(app._promptManagerValue('clip', clip), 'Latest generated action');
console.log('Keyframe prompt manager: shared tabs, keyframe-only persistence, full prompt, lock and normal Clip restoration passed');
