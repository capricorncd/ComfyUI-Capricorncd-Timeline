import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
const start = source.indexOf('    _onClipSettingChange(');
const change = new Function(`return ({${source.slice(start, source.indexOf('\n    }', start) + 6)}})._onClipSettingChange`)();
const meta = { autoPrompt: false };
const undo = []; let saves = 0;
const app = {
    _selClip: { id: 'clip', track: {} }, clipSettings: { configure() {} }, _generationSettingsMeta: () => meta,
    _recordUndo: () => undo.push(meta.autoPrompt), _ensureClipMeta: () => meta,
    _saveToWidgets: () => saves++,
};
change.call(app, {field: 'autoPrompt', value: true});
assert.equal(meta.autoPrompt, true);
change.call(app, {field: 'autoPrompt', value: false});
assert.equal(meta.autoPrompt, false);
assert.deepEqual(undo, [false, true]);
assert.equal(saves, 2);
app._selClip.track.locked = true;
change.call(app, {field: 'autoPrompt', value: true});
assert.equal(meta.autoPrompt, false);
assert.equal(saves, 2);
console.log('PASS: auto prompt boolean, undo, save and disabled settings');
