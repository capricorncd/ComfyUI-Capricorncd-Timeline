import assert from 'node:assert/strict';
import {test} from 'node:test';
import {karaokeRows, karaokeUnits, karaokeFrame} from '../js/editor/Karaoke.js';

test('place song at playhead, snap absolute boundaries and keep clip-local milliseconds', () => {
    const rows = karaokeRows({lines: [
        {text: 'end', start_ms: 2130, end_ms: 3110},
        {text: 'draft', start_ms: null, end_ms: 200},
        {text: ' ', start_ms: 100, end_ms: 200},
        {text: 'Hello world', start_ms: 522, end_ms: 2130, words: [
            {text: 'Hello', start_ms: 530, end_ms: 1000},
            {text: ' world', start_ms: 1230, end_ms: 2130},
        ]},
    ]}, 2, 24);
    assert.equal(rows.length, 2);
    assert.equal(rows[0].startTime * 24, 61);
    assert.equal(rows[0].duration * 24, 38);
    assert.equal(rows[1].startTime * 24, 99);
    assert.deepEqual(rows[0].karaoke, {duration_ms: 1608, words: [
        {text: 'Hello', start_ms: 8, end_ms: 478},
        {text: 'world', start_ms: 708, end_ms: 1608},
    ]});
});

test('word timing keeps punctuation, pauses and missing intervals', () => {
    const [row] = karaokeRows({lines: [{text: '月光，落在 你身旁。', start_ms: 0, end_ms: 2000, words: [
        {text: '月光', start_ms: 0, end_ms: 500},
        {text: '落在', start_ms: null, end_ms: null},
        {text: '你', start_ms: 1000, end_ms: 1250},
        {text: '身旁', start_ms: 1500, end_ms: 2000},
    ]}]}, 0, 24);
    const units = karaokeUnits(row.text, row.karaoke, 'word');
    assert.deepEqual(units.map(u => [u.text, u.start, u.end]), [
        ['月光，', 0, 0.25], ['落在 ', 0.25, 0.5], ['你', 0.5, 0.625], ['身旁。', 0.75, 1],
    ]);
    for (const u of units) Object.assign(u, {pad: 5, advance: 30, width: 40});
    assert.deepEqual(karaokeFrame(units, 'sweep', 0.125, 10), [0, 20, 0]);
    assert.deepEqual(karaokeFrame(units, 'sweep', 0.7, 10), [3, 0, 0]);
    assert.deepEqual(karaokeFrame(units, 'neon', 0.7, 10), [-1, 0, 0]);
    assert.deepEqual(karaokeFrame(units, 'bounce', 0.875, 10), [3, 40, 10]);
    const chars = karaokeUnits(row.text, row.karaoke, 'char');
    assert.equal(chars.map(u => u.text).join(''), row.text);
    assert.equal(chars[1].start, 0.125);
    assert.equal(chars[5].start, 0.75);
});

test('preserve word boundaries with no times and re-segment edited lyrics', () => {
    const [row] = karaokeRows({lines: [{text: 'replay', start_ms: 100, end_ms: 500,
        words: [{text: 're'}, {text: 'play'}]}]}, 0, 30);
    assert.deepEqual(karaokeUnits(row.text, row.karaoke, 'word').map(u => u.start), [0, 0.5]);
    assert.deepEqual(karaokeUnits('Hello world!', row.karaoke, 'word').map(u => u.text), ['Hello ', 'world!']);
    assert.deepEqual(karaokeUnits('a\u0301月', null, 'char').map(u => u.text), ['a\u0301', '月']);
});
