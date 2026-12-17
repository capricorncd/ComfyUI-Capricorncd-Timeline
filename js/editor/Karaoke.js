import { decodeClipTimingSecs } from '../timecode.js';

const characters = new Intl.Segmenter(undefined, {granularity: 'grapheme'});
const words = new Intl.Segmenter(undefined, {granularity: 'word'});

// The music app exports absolute milliseconds. Store offsets from the line
// so moving or duplicating a subtitle never shifts its internal rhythm.
export function karaokeRows(lyrics, offset, fps) {
    if (!Array.isArray(lyrics?.lines)) return [];
    const rows = [];
    for (const line of lyrics.lines) {
        const text = typeof line?.text === 'string' ? line.text.trim() : '';
        if (!text) continue;
        const {start_ms: start, end_ms: end} = line;
        if (!Number.isFinite(start) || !Number.isFinite(end) || start < 0 || end <= start) continue;
        const duration = end - start;
        const timing = decodeClipTimingSecs(start + offset * 1000, duration, null, fps);
        const aligned = [];
        let previous = start;
        for (const word of Array.isArray(line.words) ? line.words : []) {
            if (!word?.text || typeof word.text !== 'string' || !word.text.trim()) continue;
            const {start_ms: from, end_ms: to} = word;
            const valid = Number.isFinite(from) && Number.isFinite(to) && from >= previous && to > from && to <= end;
            aligned.push({text: word.text.trim(), start_ms: valid ? from - start : null, end_ms: valid ? to - start : null});
            if (valid) previous = to;
        }
        rows.push({...timing, text, karaoke: {duration_ms: duration, words: aligned}});
    }
    return rows.sort((a, b) => a.startTime - b.startTime);
}

function splitText(text, segmenter, start, end) {
    const parts = [];
    for (const {segment, index} of segmenter.segment(text)) {
        if (!segment.trim()) continue;
        if (parts.length && /^\p{P}+$/u.test(segment)) continue;
        parts.push(parts.length ? index : 0);
    }
    return parts.map((pos, i) => ({
        text: text.slice(pos, parts[i + 1]),
        start: start + (end - start) * i / parts.length,
        end: start + (end - start) * (i + 1) / parts.length,
    }));
}

// Keep the displayed line (including spaces and punctuation) authoritative.
// Fill only missing intervals and preserve real pauses between aligned words.
export function karaokeUnits(text, karaoke, unit) {
    const duration = karaoke?.duration_ms;
    const chunks = [];
    let cursor = 0;
    if (duration > 0 && Array.isArray(karaoke.words)) {
        for (const word of karaoke.words) {
            if (!word?.text) continue;
            const index = text.indexOf(word.text, cursor);
            if (index < 0 || /[\p{L}\p{N}]/u.test(text.slice(cursor, index))) break;
            const start = word.start_ms === null ? null : word.start_ms / duration;
            const end = word.end_ms === null ? null : word.end_ms / duration;
            chunks.push({index, start, end});
            cursor = index + word.text.length;
        }
    }
    if (!chunks.length || /[\p{L}\p{N}]/u.test(text.slice(cursor))) {
        return splitText(text, unit === 'char' ? characters : words, 0, 1);
    }
    for (let i = 0; i < chunks.length;) {
        if (chunks[i].end > chunks[i].start) { i++; continue; }
        const first = i;
        while (i < chunks.length && !(chunks[i].end > chunks[i].start)) i++;
        const start = chunks[first - 1]?.end ?? 0;
        const end = chunks[i]?.start ?? 1;
        for (let j = first; j < i; j++) {
            chunks[j].start = start + (end - start) * (j - first) / (i - first);
            chunks[j].end = start + (end - start) * (j + 1 - first) / (i - first);
        }
    }
    return chunks.flatMap(({index, start, end}, i) => {
        const part = text.slice(i ? index : 0, chunks[i + 1]?.index);
        return unit === 'char' ? splitText(part, characters, start, end) : [{text: part, start, end}];
    });
}

// Preview and export use the same frame decisions. During a rest only
// the sweep retains its completed words. A jump always lands at word end.
export function karaokeFrame(units, effect, position, rise) {
    const index = units.findIndex(word => position < word.end);
    const word = units[index];
    if (effect === 'sweep') {
        if (!word) return [units.length, 0, 0];
        if (position <= word.start) return [index, 0, 0];
        const fraction = (position - word.start) / (word.end - word.start);
        return [index, word.pad + Math.round(word.advance * fraction), 0];
    }
    if (!word || position < word.start || word.end <= word.start) return [-1, 0, 0];
    const progress = (position - word.start) / (word.end - word.start);
    return [index, word.width, effect === 'bounce' ? Math.round(rise * Math.sin(Math.PI * progress)) : 0];
}

// Rasterize each unit twice, with room for its outline and shadow. Moving an
// isolated tile keeps the neighbouring glyphs intact, even with italic fonts.
export function karaokeSheet(ctx, m, lines, x, y, fontSize, spacing, measure, draw) {
    const rise = Math.round(fontSize * 0.22);
    const neon = m.karaokeEffect === 'neon';
    const pad = Math.ceil(fontSize * (neon ? 0.55 : 0.28) + ctx.lineWidth
        + ctx.shadowBlur * 2 + Math.max(Math.abs(ctx.shadowOffsetX), Math.abs(ctx.shadowOffsetY)));
    const height = Math.ceil(fontSize * 1.5) + pad * 2;
    const units = [];
    let sx = 0;
    for (const [i, line] of lines.entries()) {
        const parts = karaokeUnits(line, lines.length === 1 ? m.karaoke : null, m.karaokeUnit);
        const widths = parts.map(part => measure(ctx, part.text, spacing));
        const width = widths.reduce((sum, w) => sum + w, 0) + (parts.length - 1) * spacing;
        let left = x - (m.align === 'left' ? 0 : m.align === 'right' ? width : width / 2);
        for (const [j, part] of parts.entries()) {
            // Keep the gap for layout, but spend the entire note sweeping visible text.
            const advance = Math.max(1, Math.ceil(measure(ctx, part.text.trimEnd(), spacing)));
            units.push({...part, pad, advance, sx, width: advance + pad * 2,
                x: Math.round(left) - pad, y: Math.round(y + i * fontSize * 1.25 - height / 2)});
            sx += advance + pad * 2;
            left += widths[j] + spacing;
        }
    }
    if (lines.length > 1) units.forEach((part, i) => {
        part.start = i / units.length;
        part.end = (i + 1) / units.length;
    });
    const canvas = document.createElement('canvas');
    canvas.width = sx;
    canvas.height = height * 2;
    const paint = canvas.getContext('2d');
    paint.font = ctx.font;
    paint.textAlign = 'left';
    paint.textBaseline = 'middle';
    paint.lineJoin = 'round';
    paint.lineWidth = ctx.lineWidth;
    paint.globalAlpha = ctx.globalAlpha;
    for (const lit of [false, true]) {
        const glow = lit && neon;
        paint.shadowColor = glow ? m.karaokeColor : ctx.shadowColor;
        paint.shadowBlur = glow ? fontSize * 0.32 : ctx.shadowBlur;
        paint.shadowOffsetX = glow ? 0 : ctx.shadowOffsetX;
        paint.shadowOffsetY = glow ? 0 : ctx.shadowOffsetY;
        paint.strokeStyle = m.strokeColor || '#000';
        paint.fillStyle = lit ? m.karaokeColor : (m.color || '#fff');
        const baseline = height * (lit ? 1.5 : 0.5);
        for (const word of units) {
            if (m.strokeEnabled !== false && m.strokeWidth > 0) draw(paint, word.text, word.sx + pad, baseline, spacing, 'stroke');
            draw(paint, word.text, word.sx + pad, baseline, spacing, 'fill');
        }
    }
    return {canvas, units, height, rise, effect: m.karaokeEffect};
}

export function drawKaraoke(ctx, {canvas, units, height, rise, effect}, position) {
    const [current, cut, lift] = karaokeFrame(units, effect, position, rise);
    ctx.globalAlpha = 1;
    ctx.shadowColor = 'transparent';
    for (const [i, word] of units.entries()) {
        const lit = i === current ? cut : effect === 'sweep' && i < current ? word.width : 0;
        if (lit) ctx.drawImage(canvas, word.sx, height, lit, height, word.x, word.y - (i === current ? lift : 0), lit, height);
        const rest = word.width - lit;
        if (rest) ctx.drawImage(canvas, word.sx + lit, 0, rest, height, word.x + lit, word.y, rest, height);
    }
}

export function karaokeOverlay({canvas, units, rise, effect}, frameCount) {
    return {
        png: canvas.toDataURL('image/png'),
        tiles: units.map(word => [word.sx, word.width, word.x, word.y]),
        sweep: effect === 'sweep',
        frames: Array.from({length: frameCount}, (_, i) => karaokeFrame(units, effect, i / frameCount, rise)),
    };
}
