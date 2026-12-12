import '../components/Dialog.js';
import '../components/Button.js';
import { iconHtml } from '../cap_icons.js';
import { makeT } from '../cap_i18n.js';
import { referenceTimeline } from './ReferenceTimeline.js';
import { t as T } from '../i18n/timeline_editor.js';

const t = makeT({
    en: {range: 'Intervals', rangeHelp: 'e.g. 1,3,5-90 (inclusive)', exclude: 'Exclude', invalid: 'Use interval numbers and inclusive ranges, e.g. 1,3,5-90.', title: 'Run keyframe intervals', hint: 'Select intervals to run; uncheck to exclude. Long intervals use the generator’s maximum segment duration (15 seconds by default) unless a connected overlap window config is enabled. Each result is kept separately in Trim Video at its original position, with excess frames trimmed.', all: 'Select all', none: 'Clear selection', run: 'Run selected', cancel: 'Cancel'},
    zh: {range: '区间编号', rangeHelp: '例如 1,3,5-90（含 90）', exclude: '除外', invalid: '请输入区间编号或包含两端的范围，例如 1,3,5-90。', title: '运行关键帧区间', hint: '勾选执行，取消勾选即排除。超过分段最大时长（默认 15 秒）的区间会分段续接。连接并启用重叠窗口配置后，每个区间整段采样。生成结果分别加入修剪视频管理，按原位置对齐并裁掉多余帧。', all: '全选', none: '全不选', run: '运行所选区间', cancel: '取消'},
    ja: {range: '区間番号', rangeHelp: '例：1,3,5-90（90 を含む）', exclude: '除外', invalid: '区間番号または範囲を入力してください（例：1,3,5-90）。', title: 'キーフレーム区間を実行', hint: '実行する区間を選択してください。最大セグメント長（既定は15秒）を超える区間は分割して引き継ぎます。重複ウィンドウ設定を接続して有効にすると、区間ごとにまとめてサンプリングします。各動画は元の位置とトリム範囲で動画編集に追加されます。', all: 'すべて選択', none: '選択解除', run: '選択区間を実行', cancel: 'キャンセル'},
});

export function parseIntervalSelection(value, count) {
    if (!value.trim()) return null;
    const selected = new Set();
    for (const token of value.replaceAll('，', ',').split(',')) {
        const match = token.trim().match(/^(\d+)(?:\s*-\s*(\d+))?$/);
        if (!match) throw new Error('Invalid interval range');
        const start = Number(match[1]), end = Number(match[2] || match[1]);
        if (start < 1 || end < start || !Number.isSafeInteger(end)) throw new Error('Invalid interval range');
        for (let index = start; index <= Math.min(end, count); index++) selected.add(index);
    }
    return selected;
}

export function keyframeIntervals(duration, fps, points = []) {
    const end = Math.round(duration * fps);
    const starts = new Map();
    for (const point of points) {
        const frame = Math.round(point.time * fps);
        if (frame >= 0 && frame < end) starts.set(frame, point);
    }
    if (!starts.size) return [];
    if (!starts.has(0)) starts.set(0, {description: ''});
    const frames = [...starts.keys()].sort((a, b) => a - b);
    return frames.map((start, i) => ({start_frame: start, end_frame: frames[i + 1] ?? end, prompt: starts.get(start).description || '', ...(starts.get(start).generation ? {generation: {...starts.get(start).generation}} : {})}));
}

function clipKeyframeRun(editor, clip) {
    const meta = editor._ensureClipMeta(clip);
    if ((meta.agent || 'MiniMaxH3') !== 'MiniMaxH3') return null;
    const target = editor._directorKeyframes.target(clip);
    if (!target) return null;
    const saved = editor._directorKeyframes.points(target);
    const fps = editor.getFps();
    const points = saved.map(point => ({
        time: (point.time - target.start) / target.rate, description: point.description, generation: point.generation,
    }));
    const intervals = keyframeIntervals(clip.duration, fps, points);
    if (!intervals.length) return null;
    for (const [index, interval] of intervals.entries()) {
        interval.generation = {useAudioTrackAudio: false, autoPrompt: false, saveLatent: false,
            referencePrevious: false, seed: -1, ...interval.generation};
        if (!interval.generation.referencePrevious) continue;
        let previousClip = clip, previousEnd = interval.start_frame;
        if (index === 0) {
            previousClip = [...clip.track.clips].filter(row => row !== clip && row.endTime <= clip.startTime + 1 / fps)
                .sort((a, b) => b.endTime - a.endTime)[0];
            if (!previousClip) continue;
            previousEnd = Math.round(previousClip.duration * fps);
        }
        interval.previous_clip_id = String(previousClip.id);
        interval.previous_end_frame = previousEnd;
        const previousMeta = editor._ensureClipMeta(previousClip);
        const versions = [...(previousMeta.generatedVideos || []), ...(previousMeta.h3Drafts || [])];
        const previousTarget = editor._directorKeyframes.target(previousClip);
        const hasKeyframes = previousTarget && editor._directorKeyframes.points(previousTarget).length > 0;
        const match = versions.find(row => row.enabled !== false && row.file &&
            (row.keyframe_segment ? row.keyframe_segment.fps === fps && row.keyframe_segment.end_frame === previousEnd
                : previousClip !== clip && !hasKeyframes));
        if (match) interval.previous_output_video = match.file;
    }
    return {clip_id: String(clip.id), clip_start_ms: Math.round(clip.startTime * 1000), fps,
        ...(!target.local ? {reference: {id: target.media.id, start: target.start, rate: target.rate}} : {}), intervals};
}

export function selectedKeyframeRun(editor, selected = null) {
    const target = selected?.target || editor._directorKeyframes?.selectedTarget();
    if (!target || target.clip.track.locked) return null;
    const run = clipKeyframeRun(editor, target.clip);
    if (!run) return null;
    const point = selected?.point || editor._directorKeyframes.selection.point;
    if (!editor._directorKeyframes.points(target).includes(point)) return null;
    const frame = Math.round((point.time - target.start) / target.rate * run.fps);
    const interval = run.intervals.find(row => row.start_frame === frame);
    return interval ? {action: 'normal', keyframe_runs: [{...run, intervals: [interval]}]} : null;
}

/** Convert Clip-local frame bounds to source-video seconds, including trims and speed. */
function intervalPreviewParts(editor, clip, run, interval) {
    const start = interval.start_frame / run.fps, end = interval.end_frame / run.fps;
    if (run.reference) {
        const media = editor._findMediaById(run.reference.id);
        const item = media?.video_trim ? editor._findMediaById(media.video_trim.source_id) : media;
        if (!item?.file) return [];
        const location = editor._mediaStatus.get(`video:${item.file}`)?.location || item.location || 'input';
        const {start: offset, rate} = run.reference;
        return [{url: location === 'output' ? editor._outputVideoUrl(item.file) : editor._assetFileUrl(item.file, 'video', location),
            start: offset + start * rate, end: offset + end * rate, rate}];
    }

    const meta = editor._ensureClipMeta(clip);
    const refs = referenceTimeline(editor, clip).videos.map(row => {
        const trim = !meta.referenceTimeline && editor._findMediaById(row.media_id)?.video_trim;
        if (!trim) return row;
        const original = editor._findMediaById(trim.source_id);
        return {...row, file: original?.file, location: original?.location, trim_in_sec: trim.start,
            trim_out_sec: trim.start + trim.duration, playback_rate: trim.rate};
    });
    const rows = [...refs,
        ...editor._clipGeneratedVideos(meta).map(row => ({...row, location: 'output'})),
        ...editor._draftPreviewVideos(meta, clip).map(row => ({...row, location: 'output'}))];
    const spans = [];
    for (const row of rows) {
        if (!row.file || row.enabled === false) continue;
        const at = row.edit_start_sec || 0;
        const begin = Math.max(start, at);
        const finish = Math.min(end, at + (editor._genEffectiveDurationSec(row) ?? clip.duration));
        if (begin < finish) spans.push({row, at, begin, finish});
    }
    // An interval may span several files. Prefer its reference, then the latest
    // enabled output, using draft footage for any uncovered portion.
    const cuts = [...new Set(spans.flatMap(span => [span.begin, span.finish]))].sort((a, b) => a - b);
    const parts = [];
    for (let i = 1; i < cuts.length; i++) {
        const span = spans.find(s => s.begin <= cuts[i - 1] && cuts[i] <= s.finish);
        if (!span) continue;
        const {row, at} = span;
        const rate = row.playback_rate || 1, offset = row.trim_in_sec || 0;
        const url = row.location === 'output' ? editor._outputVideoUrl(row.file) : editor._assetFileUrl(row.file, 'video', row.location);
        const from = offset + (cuts[i - 1] - at) * rate, to = offset + (cuts[i] - at) * rate;
        const last = parts.at(-1);
        if (last && last.url === url && last.rate === rate && last.end === from) last.end = to;
        else parts.push({url, start: from, end: to, rate});
    }
    return parts;
}

function bindIntervalPreviews(editor, dialog, checks) {
    const popup = document.createElement('div');
    popup.className = 'cat-te-output-video-hover-preview';
    popup.popover = 'manual';
    const video = document.createElement('video');
    video.className = 'cat-te-output-video-hover-video';
    video.muted = true;
    video.playsInline = true;
    popup.append(video);
    dialog.append(popup);
    let frame = 0, anchor = null;
    const hide = () => {
        if (!anchor) return;
        anchor = null;
        cancelAnimationFrame(frame);
        video.onloadedmetadata = video.onerror = null;
        video.pause();
        video.removeAttribute('src');
        video.load();
        if (popup.matches(':popover-open')) popup.hidePopover();
    };
    const show = ({input, clip, run, interval}) => {
        const label = input.parentElement;
        if (anchor === label) return;
        hide();
        const parts = intervalPreviewParts(editor, clip, run, interval);
        if (!parts.length) { label.title = T('no_matching_videos'); return; }
        label.removeAttribute('title');
        anchor = label;
        let index = 0;
        const startPart = () => {
            const part = parts[index];
            const play = () => {
                if (anchor !== label) return;
                if (part.start >= video.duration) { hide(); return; }
                video.currentTime = part.start;
                video.playbackRate = part.rate;
                editor._positionOutputVideoHoverPreview(label, popup);
                void video.play().catch(() => {});
            };
            if (video.getAttribute('src') === part.url && video.readyState >= 1) play();
            else { video.onloadedmetadata = play; video.src = part.url; }
        };
        const tick = () => {
            if (!dialog.open || !dialog.isConnected) { hide(); return; }
            if (video.ended || (!video.seeking && video.readyState >= 2 && video.currentTime >= parts[index].end)) {
                index = (index + 1) % parts.length;
                startPart();
            }
            if (anchor === label) frame = requestAnimationFrame(tick);
        };
        video.onerror = () => { label.title = T('no_matching_videos'); hide(); };
        popup.showPopover();
        editor._positionOutputVideoHoverPreview(label, popup);
        startPart();
        frame = requestAnimationFrame(tick);
    };
    for (const check of checks) {
        const label = check.input.parentElement;
        label.addEventListener('mouseenter', () => show(check));
        label.addEventListener('mouseleave', () => { if (anchor === label) hide(); });
        check.input.addEventListener('focus', () => { if (check.input.matches(':focus-visible')) show(check); });
        check.input.addEventListener('blur', () => { if (anchor === label) hide(); });
    }
    dialog.addEventListener('wheel', hide, {passive: true});
    dialog.addEventListener('close', hide, {once: true});
}

export async function confirmKeyframeRun(editor, clips) {
    const fps = editor.getFps();
    const runs = clips.map(clip => clipKeyframeRun(editor, clip)).filter(Boolean);
    if (!runs.length) return {};
    const dialog = document.createElement('cap-dialog');
    dialog.className = 'cat-te-keyframe-run';
    const title = document.createElement('span'); title.slot = 'title'; title.textContent = t('title');
    const body = document.createElement('div'); body.className = 'cat-te-keyframe-run-body';
    const hint = document.createElement('p'); hint.textContent = t('hint'); body.append(hint);
    const rangeHeader = document.createElement('div'); rangeHeader.className = 'cat-te-keyframe-range-header';
    const rangeLabel = document.createElement('label'); rangeLabel.textContent = t('range');
    const range = document.createElement('input'); range.type = 'text'; range.placeholder = '1,3,5-90';
    range.id = 'cat-te-keyframe-range'; rangeLabel.htmlFor = range.id;
    const info = document.createElement('span'); info.className = 'cat-te-info-tip'; info.tabIndex = 0;
    info.setAttribute('aria-label', t('rangeHelp')); info.innerHTML = iconHtml('info', 14);
    const help = document.createElement('span'); help.className = 'cat-te-info-tip-pop'; help.textContent = t('rangeHelp');
    info.append(help);
    const excludeLabel = document.createElement('label'); excludeLabel.className = 'cat-te-keyframe-exclude';
    const exclude = document.createElement('input'); exclude.type = 'checkbox'; exclude.checked = false;
    excludeLabel.append(exclude, t('exclude'));
    rangeHeader.append(rangeLabel, info, excludeLabel);
    const error = document.createElement('p'); error.setAttribute('role', 'status'); error.hidden = true;
    body.append(rangeHeader, range, error);
    const checks = [];
    for (const run of runs) {
        const clip = clips.find(clip => String(clip.id) === run.clip_id);
        const heading = document.createElement('strong');
        heading.className = 'cat-te-keyframe-run-heading';
        heading.textContent = clip.name || run.clip_id;
        body.append(heading);
        run.intervals.forEach(interval => {
            interval.number = checks.length + 1;
            const label = document.createElement('label');
            label.className = 'cat-te-keyframe-interval';
            const input = document.createElement('input'); input.type = 'checkbox'; input.checked = true;
            const text = document.createElement('span'); text.className = 'cat-te-keyframe-interval-content';
            const header = document.createElement('span'); header.className = 'cat-te-keyframe-interval-header';
            const number = document.createElement('span'); number.className = 'cat-te-keyframe-interval-number'; number.textContent = String(interval.number).padStart(2, '0');
            const time = document.createElement('span'); time.textContent = `${(interval.start_frame / fps).toFixed(2)}–${(interval.end_frame / fps).toFixed(2)} s`;
            header.append(number, time); text.append(header);
            if (interval.prompt) { const prompt = document.createElement('small'); prompt.textContent = interval.prompt; text.append(prompt); }
            label.append(input, text); body.append(label); checks.push({input, clip, run, interval});
        });
    }
    const footer = document.createElement('div'); footer.slot = 'footer'; footer.className = 'cat-te-keyframe-run-actions';
    const buttons = {};
    for (const action of ['all', 'none', 'cancel', 'run']) {
        const button = document.createElement('cap-button'); button.textContent = t(action);
        if (action === 'run') button.setAttribute('variant', 'primary');
        buttons[action] = button; footer.append(button);
    }
    const update = () => { buttons.run.disabled = !error.hidden || !checks.some(row => row.input.checked); };
    body.addEventListener('change', update);
    const applyRange = () => {
        try {
            const selected = parseIntervalSelection(range.value, checks.length);
            checks.forEach((row, index) => { row.input.checked = selected === null || (exclude.checked ? !selected.has(index + 1) : selected.has(index + 1)); });
            error.hidden = true;
        } catch { error.textContent = t('invalid'); error.hidden = false; }
        update();
    };
    range.addEventListener('input', applyRange); exclude.addEventListener('change', applyRange);
    for (const action of ['all', 'none']) buttons[action].onclick = () => {
        range.value = ''; error.hidden = true; checks.forEach(row => { row.input.checked = action === 'all'; }); update();
    };
    dialog.append(title, body, footer); editor._overlay.append(dialog);
    bindIntervalPreviews(editor, dialog, checks);
    return new Promise(resolve => {
        let result = null;
        buttons.cancel.onclick = () => dialog.close();
        buttons.run.onclick = () => {
            result = {action: 'normal', keyframe_runs: runs.map(run => ({...run,
                intervals: checks.filter(row => row.run === run && row.input.checked).map(row => row.interval),
            }))};
            dialog.close();
        };
        dialog.addEventListener('close', () => { dialog.remove(); resolve(result); }, {once: true});
        dialog.showModal();
    });
}

export function addKeyframeVideo(rows, video, file, id) {
    if (rows.some(row => row.file === file)) return rows;
    const part = video.keyframe_segment;
    const start = part.start_frame / part.fps, duration = (part.end_frame - part.start_frame) / part.fps;
    const trim = part.trim_frames / part.output_fps;
    return [{id, file, enabled: true, muted: false, prompt: part.prompt || '', h3_trim_applied: true,
        keyframe_segment: part, edit_start_sec: start, trim_in_sec: trim, trim_out_sec: trim + duration,
        duration_sec: part.raw_frames / part.output_fps}, ...rows.map(row => {
            const rowStart = row.edit_start_sec || 0;
            const rowEnd = rowStart + ((row.trim_out_sec ?? row.duration_sec ?? Infinity) - (row.trim_in_sec || 0)) / (row.playback_rate || 1);
            return rowStart < start + duration - 1e-7 && rowEnd > start + 1e-7 ? {...row, enabled: false} : row;
        })];
}
