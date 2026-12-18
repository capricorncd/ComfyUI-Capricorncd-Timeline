import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {restoreClipMentions} from '../js/prompt_text.js';

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
const helpers = source.slice(source.indexOf('function joinPromptParts('), source.indexOf('function genVideoUid('));
const scope = new Function(helpers + '\nreturn {joinPromptParts,migrateProjectSettingPrompts};')();
function method(name) {
    const start = source.indexOf('    ' + name + '(');
    return new Function('parseSchemaVersion', 'T', 'promptIncludesFromClipJson', 'migrateProjectSettingPrompts', 'joinPromptParts', 'restoreClipMentions', 'mediaKindFromFilename',
        `return ({${source.slice(start, source.indexOf('\n    }', start) + 6)}}).${name}`)(
        p => Number(p.schema_version) || 1, key => key, c => c.prompt_includes || ['clip'],
        scope.migrateProjectSettingPrompts, scope.joinPromptParts, restoreClipMentions, (_, kind) => kind);
}
const editor = {_loadMediaStarsForDir(){}, _hydrateMediaCatalog(){},
    _currentVersion:()=> 'test', _currentSchemaVersion:()=>5};
for (const name of ['_migrateProjectDocument','_migrateLegacyClipPrompts','_migrateProjectSchema3To4']) editor[name] = method(name);
const prompt = sound => `  # 保留注释\r\nsubject_definitions:\r\n角色\r\n\r\nsummary:\r\n总结\r\nretention_analysis:\r\n原样\r\ndetailed_description:\r\n动作\r\noverall_soundscape:\r\n${sound}\r\nnon_diegetic_music:\r\nn/a.\r\ncustom_section:\r\n日本語 / English  \r\n`;
const project = {schema_version:4, name:'preserve', media:[], settings:{
    prepend_prompt:'  风格\n# comment\n', append_prompt:'non_diegetic_music:\nn/a.',
    negative_prompt:'stale legacy setting',
}, tracks:[{type:'director',clips:[{id:'a',prompt:prompt('雨声')},{id:'b',prompt:prompt('鸟鸣')}]}]};
const before = structuredClone(project);
let imported = editor._migrateProjectDocument(project);
for (let n=0;n<3;n++) {
    assert.deepEqual(imported.tracks[0].clips.map(c=>c.prompt), project.tracks[0].clips.map(c=>c.prompt));
    assert.equal(imported.settings.append_prompt, project.settings.append_prompt);
    assert.equal(imported.settings.prepend_prompt, project.settings.prepend_prompt);
    imported = editor._migrateProjectDocument(JSON.parse(JSON.stringify(imported)));
}
assert.deepEqual(project, before, 'import does not mutate the input document');
const blank = editor._migrateProjectDocument({...project,settings:{prepend_prompt:'',append_prompt:'',negative_prompt:'do not resurrect'}});
assert.equal(blank.settings.append_prompt,'');
const stale = structuredClone(project);
stale.tracks[0].clips[0].ai_prompt='old duplicated prompt';
stale.tracks[0].clips[0].detailed_description='old duplicated description';
assert.equal(editor._migrateProjectDocument(stale).tracks[0].clips[0].prompt,project.tracks[0].clips[0].prompt);
const legacy = editor._migrateProjectDocument({schema_version:3,media:[],settings:{append_prompt:'non_diegetic_music:\nn/a.'},
    tracks:[{clips:[{prompt:'subject_definitions:\n角色',detailed_description:'动作\noverall_soundscape:\n雨声'}]}]});
assert(legacy.tracks[0].clips[0].prompt.includes('overall_soundscape:\n雨声'));
assert.equal(legacy.settings.append_prompt,project.settings.append_prompt,'legacy field migration never promotes local sounds');
assert(!source.includes('splitH3ProjectPrompt('));
const refs = {schema_version:4, settings:{prepend_prompt:'@天空'}, media:['若曦','音沐','动作','天空'].map((name,i) =>
    ({id:String(i),name,kind:i===2?'video':'image',file:name})),tracks:[{type:'director',clips:[
    {media_ids:['0','1','2','3'],prompt:'<Picture 1>看向远方\n// @音沐\n<Video 1>',keyframes:{points:[{description:'<Video 1>'},{description:''}]}},
    {media_ids:['0','1'],media_enabled:[false,true],prompt:'image0转头',agent:'Bernini'},
    {media_ids:['0','0'],prompt:'缓慢推近'},
]}]};
const migrated = editor._migrateProjectDocument(refs);
const [shot, bernini, plain] = migrated.tracks[0].clips;
assert.equal(shot.prompt,'@若曦 看向远方\n// @音沐\n@动作');
assert.deepEqual(shot.keyframes.points.map(p=>p.description),['@动作\n@若曦','']);
assert.equal(bernini.prompt,'@音沐 转头');
assert.equal(plain.prompt,'缓慢推近\n@若曦');
plain.prompt='缓慢推近';
assert.equal(editor._migrateProjectDocument(migrated).tracks[0].clips[2].prompt,'缓慢推近');
const shared = {media:['入室','回首'].map((name,i)=>({id:String(i),name,kind:'image',file:'room.png'})),
    tracks:[{type:'director',clips:[{media_ids:['1'],prompt:'Picture 1',clip_role:'first_last'}]}],schema_version:4};
const catalog = {...editor, _hydrateMediaCatalog:method('_hydrateMediaCatalog'), _parseMediaMeta:()=>({}), _stripLegacyClipFiles(){}};
const restored = catalog._migrateProjectDocument(shared);
assert.equal(restored.tracks[0].clips[0].prompt,'@回首');
assert.deepEqual(method('_serializeMediaCatalog').call({_projectResources:restored.media}).map(row=>row.id),['0','1']);
console.log('PASS: prompt import is lossless for schema 4, repeated loads, blank globals, stale aliases and clip-local legacy sounds');
