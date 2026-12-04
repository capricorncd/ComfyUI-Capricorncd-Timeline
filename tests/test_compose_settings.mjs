/*!
 * Copyright (c) 2026 capricorncd
 * SPDX-License-Identifier: Apache-2.0
 * See ../LICENSE for the full license text.
 */

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
const positions = source.slice(source.indexOf('const WATERMARK_FIXED_POSITIONS'), source.indexOf('const WATERMARK_POSITION_LABELS'));
const stored = new Map();
const storage = { getItem: key => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value) };
class FixedDate extends Date {
    constructor() { super(2026, 8, 11, 14, 35, 20); }
}
function method(name, fetch = null) {
    let start = source.indexOf(`    ${name}(`);
    if (start < 0) start = source.indexOf(`    async ${name}(`);
    assert(start >= 0);
    const end = source.indexOf('\n    }', start) + 6;
    return new Function('T', 'Date', 'fetch', 'api', 'localStorage', 'STORAGE_COMPOSE_PREFIX', positions + `return ({${source.slice(start, end)}}).${name}`)(
        key => key, FixedDate, fetch, {apiURL: path => path}, storage, 'compose.');
}
function fixture() {
    const app = {
        composeModal:{}, _composeDone:true, _composeBusy:false,
        composeFilenameInput:{value:'Custom_20260911_130000.mp4'},
        composeResolutionSelect:{value:'project'}, composeQualitySelect:{value:'maximum'},
        composeRunBtn:{textContent:'open_folder_btn',disabled:false},
        _watermark:{enabled:true,text:{content:'Test'},image:{file:'logo.png'},opacity:50},
        _lastComposeOutput:{filename:'old.mp4'},
        _safeProjectFilename:()=> 'Project',
        getPreviewSize:()=>({w:1344, h:768}),
        getFps:()=>24,
        _setComposeStatus(text){this.status=text;}, _saveToWidgets(){}, _buildProject:()=>({tracks:[]}),
        _composeSubtitleOverlays:async()=>({subtitle1:'preview-png'}),
    };
    for (const name of ['_composeExportSettings','_composeDefaultFilename','_onComposeSettingsChange']) app[name]=method(name);
    app._composeSubmittedSettings=JSON.parse(JSON.stringify(app._composeExportSettings()));
    return app;
}
{
    const app = fixture();
    app.composeDirectory = { value: 'D:/selected', disabled: false, validate: async () => true,
        get exportSettings() { return this.value ? { output_directory: this.value } : { filename_prefix: 'cap_timeline_compose/' }; },
        remember(value) { this.saved = value; } };
    app._onComposeSettingsChange();
    assert.equal(app._composeDone, false, 'directory change invalidates old reveal action');
    let payload;
    const run = method('_runComposeVideoExport', async (url, options) => {
        payload = JSON.parse(options.body);
        return { ok: true, json: async () => ({ filename: 'chosen.mp4', reveal_token: 'external',
            outputs: [{ filename: 'chosen.mp4', path: 'D:/selected/chosen.mp4' }] }) };
    });
    await run.call(app);
    assert.equal(payload.output_directory, 'D:/selected');
    assert.deepEqual(payload.subtitle_overlays, {subtitle1:'preview-png'});
    assert.deepEqual(app._lastComposeOutput, { reveal_token: 'external' });
    assert.match(app.status, /export_saved_path/);
    assert.equal(app.composeDirectory.disabled, false);
    assert.equal(app.composeDirectory.saved, 'D:/selected');
    app.composeDirectory.value = '';
    app._onComposeSettingsChange();
    assert.equal(app._composeExportSettings().filename_prefix, 'cap_timeline_compose/');
    assert.equal(app._composeExportSettings().output_directory, undefined);
}
{
    const app=fixture();
    app._onComposeSettingsChange();
    assert.equal(app._composeDone,true,'unchanged settings keep Open Folder');
    assert.equal(app.composeFilenameInput.value,'Custom_20260911_130000.mp4');
    assert.equal(app._composeDefaultFilename(),'Project_768P_20260911_143520.mp4');
    assert.equal(app._composeDefaultFilename('My video.mp4'),'My video_768P_20260911_143520.mp4');
    app.getPreviewSize=()=>({w:1081,h:1920});
    assert.equal(app._composeDefaultFilename(),'Project_1080P_20260911_143520.mp4');
}
for (const edit of [
    a=>{a.composeResolutionSelect.value='1080p';},
    a=>{a.composeQualitySelect.value='high';},
    a=>{a.composeDirectory={exportSettings:{filename_prefix:'another/'}};},
    a=>{a._watermark.enabled=false;},
    a=>{a._watermark.text.content='New';},
    a=>{a._watermark.opacity=0;},
    a=>{a._watermark.image.file='';},
    a=>{a._watermark.image.file='new.png';},
    a=>{a._watermark.position='top-left';},
]) {
    const app=fixture();
    edit(app);
    app._onComposeSettingsChange();
    assert.equal(app._composeDone,false);
    assert.equal(app._lastComposeOutput,null);
    assert.equal(app.composeRunBtn.textContent,'compose_start_btn');
    const resolution = app.composeResolutionSelect.value === 'project' ? '768P' : '1080P';
    assert.equal(app.composeFilenameInput.value,`Custom_${resolution}_20260911_143520.mp4`);
    assert.equal(app.status,'');
}
{
    const app=fixture();
    app.composeFilenameInput.value='Manually renamed.mp4';
    app._onComposeSettingsChange();
    assert.equal(app.composeFilenameInput.value,'Manually renamed.mp4','do not overwrite user filename edits');
    assert.equal(app._composeDone,false);
}
{
    const app=fixture();
    app._composeDone=false;
    let finish, payload;
    const run=method('_runComposeVideoExport', async (url, options)=>{
        payload=JSON.parse(options.body);
        return new Promise(resolve=>{finish=()=>resolve({ok:true,json:async()=>({filename:payload.filename})});});
    });
    const pending=run.call(app);
    assert.equal(app._composeBusy,true);
    await Promise.resolve();
    app._watermark.opacity=80;
    app._onComposeSettingsChange();
    assert.equal(app.composeRunBtn.disabled,true,'do not allow simultaneous exports');
    assert.equal(payload.watermark.opacity,50,'in-flight request uses submitted settings');
    finish(); await pending;
    assert.equal(app._composeDone,false,'edits during export still invalidate the result');
    assert.equal(app.composeRunBtn.textContent,'compose_start_btn');
    assert.equal(app.composeRunBtn.disabled,false);
    assert.equal(app.composeFilenameInput.value,'Custom_768P_20260911_143520.mp4');
    const success=method('_runComposeVideoExport',async()=>({ok:true,json:async()=>({filename:'new.mp4'})}));
    await success.call(app);
    assert.equal(app._composeDone,true,'can export again without closing the modal');
    assert.equal(app.composeRunBtn.textContent,'open_folder_btn');
}
assert.match(source,/composeModal\?\.addEventListener\(event, e => this\._onComposeSettingsChange\(e\)\)/);
for (const name of ['_onWatermarkImagePicked','_removeWatermarkImageNow']) {
    assert.match(method(name).toString(), /this\._onComposeSettingsChange\(\)/, 'async watermark changes invalidate export');
}
console.log('Compose settings: parameter edits, timestamp, custom names, async edits and repeat export passed');

{
    const app = fixture();
    app.composeDirectory = { validate: async () => false };
    let submitted = false;
    await method('_runComposeVideoExport', async () => { submitted = true; }).call(app);
    assert.equal(submitted, false, 'invalid directory blocks compose');
    assert.equal(app._composeValidating, false);
}

for (const [video, audio, disabled] of [[false, false, true], [true, false, false], [false, true, false], [true, true, false]]) {
    const app = fixture();
    app.composeVideoCheck = {checked:video};
    app.composeAudioCheck = {checked:audio};
    app.composeAudioFormat = {value:'mp3',disabled:true};
    app.composeVideoFields = {};
    app._onComposeSettingsChange();
    assert.equal(app.composeRunBtn.disabled, disabled);
    assert.equal(app.composeAudioFormat.disabled, !audio);
    assert.equal(app.composeVideoFields.inert, !video);
    const settings = app._composeExportSettings();
    assert.equal(settings.export_video, video);
    assert.equal(settings.export_audio, audio);
    assert.equal(settings.audio_format, 'mp3');
}
{
    const app = fixture();
    app.composeVideoCheck = {checked:false};
    app.composeAudioCheck = {checked:false};
    const run=method('_runComposeVideoExport',()=>assert.fail('empty selection must not submit'));
    await run.call(app);
    app.composeAudioCheck.checked=true;
    app.composeAudioFormat={value:'wav'};
    app.composeFilenameInput.value='Audio.mp4';
    let payload;
    const success=method('_runComposeVideoExport',async(url,options)=>{
        payload=JSON.parse(options.body);
        return {ok:true,json:async()=>({filename:payload.filename})};
    });
    await success.call(app);
    assert.equal(payload.filename,'Audio.wav');
    assert.equal(payload.export_audio,true);
    assert.equal(payload.export_video,false);
    app.composeRange={exportRange:{start_frame:1,end_frame:24},totalFrames:48};
    app._onComposeSettingsChange();
    assert.equal(app._composeDone,false,'range changes invalidate exported output');
    assert.deepEqual(app._composeExportSettings().export_range,{start_frame:1,end_frame:24});
}
console.log('Independent video/audio selections, formats, empty selection and range changes passed');

{
    function project(name, fps) {
        const app = fixture();
        const fields = [
            ['composeVideoCheck', 'export_video', 'checkbox', true],
            ['composeAudioCheck', 'export_audio', 'checkbox', false],
            ['composeFpsInput', 'output_fps', 'number'],
            ['composeResolutionSelect', 'output_resolution', 'select', 'project'],
            ['composeQualitySelect', 'export_quality', 'select', 'maximum'],
            ['composeAudioFormat', 'audio_format', 'select', 'wav'],
        ].map(([prop, key, type, initial]) => app[prop] = {
            type, dataset: {composePref:key}, defaultChecked: initial, validity: {valid:true},
            set selectedIndex(index) { assert.equal(index, 0); this.value = initial; },
        });
        Object.assign(app, { composeModal:{querySelectorAll:()=>fields, showModal(){}}, composeRange:{configure(){}},
            _safeProjectFilename:()=>name, getFps:()=>fps, _fontCatalog:{load(){}}, _clampWatermarkMargin(){},
            _syncWatermarkUiFromState(){}, _scheduleComposePreview(){} });
        for (const name of ['_readComposePreference','_saveComposePreference','_restoreComposePreferences','_openComposeModal',
            '_defaultWatermark','_normalizeWatermark','_onWatermarkEdited','_onWatermarkImagePicked','_removeWatermarkImageNow','_deriveWatermarkMode']) {
            app[name] = method(name);
        }
        app._watermark = app._defaultWatermark();
        app._openComposeModal();
        return app;
    }
    function change(app, target, value) {
        target[target.type === 'checkbox' ? 'checked' : 'value'] = value;
        if (target.type === 'checkbox') app._onComposeSettingsChange({type:'click', target});
        app._onComposeSettingsChange({type:'change', target});
    }
    const first = project('First', 24);
    assert.equal(first.composeResolutionSelect.value, 'project');
    assert.equal(stored.size, 0, 'opening the dialog does not cache project defaults');
    change(first, first.composeResolutionSelect, '2k');
    assert.equal(first.composeFilenameInput.value, 'First_2K_20260911_143520.mp4');
    change(first, first.composeResolutionSelect, '720p');
    assert.equal(first.composeFilenameInput.value, 'First_720P_20260911_143520.mp4');
    change(first, first.composeResolutionSelect, '2k');
    change(first, first.composeQualitySelect, 'high');
    change(first, first.composeAudioCheck, true);
    change(first, first.composeAudioFormat, 'mp3');
    change(first, first.composeVideoCheck, false);
    assert.equal(first.composeFilenameInput.value, 'First_20260911_143520.mp3');
    first._watermark.enabled = true;
    first._watermark.text.content = 'Signature';
    first._watermark.opacity = 0;
    first._uploadImportBlob = async () => ({file:'logos/signature.png'});
    await first._onWatermarkImagePicked({target:{files:[{name:'signature.png'}]}});
    const next = project('Second', 30);
    const settings = next._composeExportSettings();
    assert.equal(settings.filename, 'Second_20260911_143520.mp3');
    assert.equal(settings.output_resolution, '2k');
    assert.equal(settings.output_fps, 30, 'unedited fps follows the new project');
    assert.equal(settings.export_quality, 'high');
    assert.equal(settings.export_video, false);
    assert.equal(settings.export_audio, true);
    assert.equal(settings.audio_format, 'mp3');
    assert.deepEqual(settings.watermark, first._watermark);
    change(next, next.composeVideoCheck, true);
    assert.equal(next.composeFilenameInput.value, 'Second_2K_20260911_143520.mp4');
    next.composeFilenameInput.value = 'My cut.mp4';
    change(next, next.composeFpsInput, '29.97');
    change(next, next.composeResolutionSelect, 'project');
    assert.equal(next.composeFilenameInput.value, 'My cut.mp4');
    next._removeWatermarkImageNow();
    const last = project('Third', 60);
    assert.equal(last._composeExportSettings().output_fps, 29.97);
    assert.equal(last.composeResolutionSelect.value, 'project');
    assert.equal(last._watermark.mode, 'text');
    change(last, last.composeFpsInput, '');
    assert.equal(project('Fourth', 25)._composeExportSettings().output_fps, 25);
}
console.log('Cross-project video, audio and watermark preferences passed');
