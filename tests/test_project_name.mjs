import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../js/CapTimelineEditorApp.js', import.meta.url), 'utf8');
const start = source.indexOf('    _displayWorkflowName(name) {');
const end = source.indexOf('\n    _syncBrandProjectName()', start);
const helper = source.indexOf('function workflowName(');
const alerts = [];
const app = { extensionManager: {} };
const Editor = new Function('app', 'T', `${source.slice(helper, source.indexOf('\n}', helper) + 2)}
    return class {${source.slice(start, end)}}`)(
    app, (key, params) => params?.msg ? `${key}: ${params.msg}` : key,
);

function setup(name = '新项目', path = 'workflows/子目录/旧项目.json', temporary = false) {
    const events = [];
    const workflow = {
        path, directory: path.slice(0, path.lastIndexOf('/')), isTemporary: temporary,
        changeTracker: { prepareForSave() { events.push('capture'); } },
    };
    const workflows = app.extensionManager.workflow = {
        activeWorkflow: workflow,
        getWorkflowByPath: () => undefined,
        async renameWorkflow(target, newPath) {
            assert.equal(target, workflow);
            events.push('rename');
            target.path = newPath;
            return true;
        },
        async saveWorkflow(target) {
            assert.equal(target, workflow);
            events.push('save');
        },
    };
    const editor = Object.assign(new Editor(), {
        projectNameInput: { value: name, defaultValue: '旧项目', disabled: false },
        workflowNameStatus: { setStatus(text, state) { alerts.push({ text, state }); } },
        _isNodeOnLiveGraph: () => true,
        _syncBrandProjectName() {},
        _saveToWidgets() { events.push('widgets'); },
    });
    alerts.length = 0;
    return { events, workflow, workflows, editor, input: editor.projectNameInput, update: () => editor._updateWorkflowName(workflow) };
}

for (const temporary of [false, true]) {
    const ctx = setup('  新项目  ', undefined, temporary);
    await ctx.update();
    assert.equal(ctx.workflow.path, 'workflows/子目录/新项目.json');
    assert.equal(ctx.editor.projectNameInput.value, '新项目');
    assert.equal(ctx.input.defaultValue, '新项目');
    assert.deepEqual(ctx.events, ['rename', 'widgets', 'capture', 'save']);
    assert.equal(ctx.input.disabled, false);
    assert.equal(alerts.at(-1).state, 'success');
}

for (const [name, path, expected] of [
    ['旧项目', 'workflows/子目录/旧项目.json', 'workflows/子目录/旧项目.json'],
    ['新项目.json', 'workflows/旧项目.json', 'workflows/新项目.json'],
    ['新项目', 'workflows/旧项目.app.json', 'workflows/新项目.app.json'],
]) {
    const ctx = setup(name, path);
    await ctx.update();
    assert.equal(ctx.workflow.path, expected);
    if (path === expected) assert.deepEqual(ctx.events, []);
    else assert.equal(ctx.events.at(-1), 'save');
}

for (const name of ['   ', '../escape', '..\\escape', 'invalid:name', 'ending.']) {
    const ctx = setup(name);
    await ctx.update();
    assert.equal(ctx.input.value, '旧项目');
    assert.deepEqual(ctx.events, []);
    assert.equal(alerts.at(-1).text, 'project_name_update_invalid');
}

{
    const ctx = setup();
    ctx.workflows.getWorkflowByPath = () => ({ path: 'workflows/子目录/新项目.json' });
    await ctx.update();
    assert.deepEqual(ctx.events, []);
    assert.equal(alerts.at(-1).text, 'project_name_update_exists');
}

{
    const ctx = setup();
    ctx.workflows.renameWorkflow = async () => false;
    assert.equal(await ctx.update(), false);
    assert.equal(ctx.input.value, '旧项目');
    assert.deepEqual(ctx.events, []);
}

for (const phase of ['renameWorkflow', 'saveWorkflow']) {
    const ctx = setup();
    ctx.workflows[phase] = async () => { throw new Error('disk failure'); };
    await ctx.update();
    assert.equal(ctx.input.disabled, false);
    assert.equal(ctx.input.value, phase === 'renameWorkflow' ? '旧项目' : '新项目');
    assert.equal(alerts.at(-1).state, 'error');
    assert.match(alerts.at(-1).text, /disk failure/);
    if (phase === 'renameWorkflow') assert(!ctx.events.includes('save'));
}

{
    const ctx = setup();
    let release;
    ctx.workflows.renameWorkflow = () => new Promise(resolve => { release = resolve; });
    const pending = ctx.update();
    assert.equal(ctx.input.disabled, true);
    ctx.workflows.activeWorkflow = { path: 'workflows/another.json' };
    release(true);
    assert.equal(await pending, false);
    assert.deepEqual(ctx.events, [], 'do not capture the canvas of the new tab');
    assert.equal(ctx.input.disabled, false);
}

{
    const ctx = setup();
    ctx.workflows.activeWorkflow = null;
    await ctx.update();
    assert.deepEqual(ctx.events, []);
    assert.equal(alerts.at(-1).state, 'error');
}

console.log('PASS: workflow rename/save, latest widgets, filenames, collisions, failures and workflow switching');
