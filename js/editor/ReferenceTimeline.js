import {t as T} from '../i18n/timeline_editor.js';
import '../components/ProjectVideoList.js';

/** Resolve @ references on read. The stored Clip items can still describe a previous prompt. */
export function referenceTimeline(app, clip) {
    const saved = app._ensureClipMeta(clip).referenceTimeline;
    const timeline = saved ? structuredClone(saved) : {videos: [], audios: [], per_track: false};
    const items = app._clipPreviewMediaEntries(clip);
    for (const kind of ['video', 'audio']) {
        const key = kind + 's';
        const rows = timeline[key];
        const assets = new Map(items.filter(item => item.kind === kind).map(item => [item.id, item]));
        const missing = [...assets.values()].filter(item => !rows.some(row => row.media_id === item.id));
        // Split segments keep the original track ID. Independently placed rows have their own IDs.
        const removed = rows.filter(row => !assets.has(row.media_id) && (row.id === `ref_${row.media_id}`
            || row.track_id === `ref-track-ref_${row.media_id}` || row.track_id === `ref_${row.media_id}`));
        // Only transfer edits when there is exactly one unambiguous replacement of this kind.
        if (missing.length === 1 && removed.length && removed.every(row => row.media_id === removed[0].media_id)) {
            const item = missing.pop();
            for (const row of removed) updateReferenceMedia(row, item);
        } else if (removed.length) {
            timeline[key] = rows.filter(row => !removed.includes(row));
        }
        for (const item of missing) {
            const row = {id: `ref_${item.id}`, media_id: item.id, file: item.file, location: item.location || 'input',
                enabled: item.enabled !== false, muted: false, volume: 1, edit_start_sec: 0};
            timeline[key].push(kind === 'video'
                ? {...row, trim_in_sec: 0, trim_out_sec: null, playback_rate: 1}
                : {...row, track_id: row.id, duration: clip.duration, source_offset: 0});
        }
        for (const row of timeline[key]) {
            const media = app._findMediaById(row.media_id);
            if (media) updateReferenceMedia(row, media);
            if (assets.get(row.media_id)?.enabled === false) row.enabled = false;
        }
    }
    return timeline;
}

/** A full-length trim follows the new file's end. Keep deliberate in/out cuts and track edits. */
export function updateReferenceMedia(row, {id = row.media_id, file, location = 'input'}) {
    if (row.media_id !== id) {
        if (row.id === `ref_${row.media_id}`) row.id = `ref_${id}`;
        if (row.track_id === `ref-track-ref_${row.media_id}`) row.track_id = `ref-track-ref_${id}`;
        if (row.track_id === `ref_${row.media_id}`) row.track_id = `ref_${id}`;
        row.media_id = id;
    }
    if (row.file !== file || (row.location || 'input') !== location) {
        if (row.duration_sec && row.trim_out_sec === row.duration_sec) row.trim_out_sec = null;
        delete row.duration_sec;
        delete row.source_duration;
    }
    row.file = file;
    row.location = location;
}

export function sliceReferenceTimeline(timeline, start, duration) {
    const result = structuredClone(timeline);
    for (const kind of ['videos', 'audios']) {
        result[kind] = result[kind].flatMap(row => {
            const at = Number(row.edit_start_sec) || 0;
            const rate = kind === 'videos' ? Number(row.playback_rate) || 1 : 1;
            const offset = Number(kind === 'videos' ? row.trim_in_sec : row.source_offset) || 0;
            const length = kind === 'videos'
                ? ((row.trim_out_sec ?? row.duration_sec ?? (offset + (start + duration) * rate)) - offset) / rate
                : Number(row.duration) || duration;
            const begin = Math.max(start, at), end = Math.min(start + duration, at + length);
            if (end <= begin) return [];
            row.edit_start_sec = begin - start;
            if (kind === 'videos') {
                row.trim_in_sec = offset + (begin - at) * rate;
                row.trim_out_sec = row.trim_in_sec + (end - begin) * rate;
            } else {
                row.source_offset = offset + begin - at;
                row.duration = end - begin;
            }
            return [row];
        });
    }
    return result;
}

export function referenceTimelineControls(app) {
    const st = app._genEditState;
    let tools = app.genEditModal.querySelector('.cat-te-reference-timeline-tools');
    if (!tools) {
        tools = document.createElement('div');
        tools.className = 'cat-te-reference-timeline-tools';
        app.genEditModal.querySelector('.cat-te-gen-edit-right').append(tools);
    }
    tools.querySelector('cap-project-video-list')?.stop();
    tools.replaceChildren();
    tools.hidden = !st.reference;
    const existingReset = app.genEditModal.querySelector('.cat-te-reference-reset-duration');
    if (existingReset) existingReset.hidden = !st.reference;
    const existingActions = app.genEditModal.querySelector('.cat-te-reference-time-actions');
    if (existingActions) existingActions.hidden = !st.reference;
    if (!st.reference) return;
    const assets = app._projectResources.filter(row => ['video', 'audio'].includes(row.kind));
    const addMedia = async media => {
        const clip = app._findClipById(st.clipId);
        if (!media || !clip || clip.track.locked || st.merging || app._genEditState !== st) return;
        const row = {id: `ref_${crypto.randomUUID()}`, media_id: media.id, file: media.file,
            location: media.location || 'input', edit_start_sec: st.timeline.currentTime,
            enabled: true, muted: false, volume: 1};
        if (media.kind === 'video') {
            row.trim_in_sec = 0; row.trim_out_sec = null; row.playback_rate = 1;
            await app._ensureGenVideoDuration(row);
            if (app._genEditState !== st || app._findClipById(st.clipId) !== clip || clip.track.locked) return;
            st.draft.unshift(row);
        } else {
            const buffer = await app._ensureGenVideoAudioBuffer(row.file, row.location);
            if (app._genEditState !== st || app._findClipById(st.clipId) !== clip || clip.track.locked) return;
            row.track_id = row.id; row.source_offset = 0;
            row.duration = buffer?.duration || clip.duration; row.source_duration = buffer?.duration;
            st.audioDraft.push(row);
        }
        app._applyGenEditChanges(); app._buildGenEditTimeline();
        app._syncGenEditInspector(); app._scheduleGenEditPreview();
    };
    const list = document.createElement('cap-project-video-list');
    list.setAttribute('compact', '');
    list.setVideos(assets, file => {
        const media = assets.find(row => row.file === file);
        return app._assetFileUrl(file, media.kind, media.location || 'input');
    }, (media, rect) => app._buildCtxMenu([{label:T('add_btn'),
        disabled: app._findClipById(st.clipId)?.track.locked || st.merging,
        fn:()=>void addMedia(media)}], rect.right, rect.bottom));
    const label = document.createElement('label');
    const control = document.createElement('cap-switch');
    const checkbox = document.createElement('input'); checkbox.type = 'checkbox';
    checkbox.checked = st.perTrack;
    checkbox.addEventListener('change', () => {
        if (app._genEditState !== st || st.merging) return;
        st.perTrack = checkbox.checked; app._applyGenEditChanges();
    });
    control.append(checkbox); label.append(control, document.createTextNode(T('reference_per_track')));
    tools.append(label, list);
    let reset = app.genEditModal.querySelector('.cat-te-reference-reset-duration');
    if (!reset) {
        reset = document.createElement('cap-button');
        reset.className = 'cat-te-reference-reset-duration';
        const actions = document.createElement('div');
        actions.className = 'cat-te-reference-time-actions';
        actions.append(reset);
        app.genEditModal.querySelector('.cat-te-gen-edit-actions').append(actions);
    }
    reset.hidden = false;
    reset.setAttribute('variant', 'primary');
    reset.setAttribute('size', 'regular');
    const actions = reset.parentElement;
    actions.querySelector('.cat-te-reference-sync-keyframes')?.remove();
    const syncLabel = document.createElement('label');
    syncLabel.className = 'cat-te-reference-sync-keyframes';
    const syncControl = document.createElement('cap-switch');
    const syncInput = document.createElement('input');
    syncInput.type = 'checkbox'; syncInput.checked = st.syncKeyframes === true;
    syncInput.disabled = app._findClipById(st.clipId)?.track.locked;
    syncInput.addEventListener('change', () => {
        if (app._genEditState !== st || st.merging || app._findClipById(st.clipId)?.track.locked) return;
        st.syncKeyframes = syncInput.checked;
    });
    syncControl.append(syncInput);
    syncLabel.append(syncControl, document.createTextNode(T('reference_sync_keyframes')));
    actions.append(syncLabel);
    reset.textContent = T('reference_reset_clip_time');
    reset.disabled = app._findClipById(st.clipId)?.track.locked;
    reset.onclick = () => {
        const clip = app._findClipById(st.clipId);
        if (!clip || clip.track.locked || st.merging || app._genEditState !== st) return;
        app._pullGenEditDraftFromTimeline();
        const ends = [
            ...st.draft.filter(row=>row.enabled!==false).map(row=>(Number(row.edit_start_sec)||0)+(app._genEffectiveDurationSec(row)||0)),
            ...st.audioDraft.filter(row=>row.enabled!==false).map(row=>(Number(row.edit_start_sec)||0)+(Number(row.duration)||0)),
        ];
        const duration = Math.max(0, ...ends);
        if (!(duration > 0)) return;
        app._recordUndo();
        app._applyGenEditChanges();
        if (st.syncKeyframes) {
            const meta = app._ensureClipMeta(clip);
            syncReferenceKeyframes(meta.video_shots?.points || [], clip.duration, duration, app.getFps());
        }
        clip.duration = duration;
        app._rememberResourceTiming(clip);
        clip._applyPosition();
        clip.track.arrangeClips();
        app._ensureTimelineLength(clip.endTime);
        app._refreshTimelineDuration();
        // Marker percentages depend on parent duration, including newly visible points.
        app._directorKeyframes?.sync(clip);
        app._directorKeyframes?.refreshPanel();
        app._saveToWidgets();
        app._syncSelectedClip();
        app._buildGenEditTimeline();
        app._scheduleGenEditPreview();
    };
}

// Scale Clip-local times only when explicitly updating the parent duration.
export function syncReferenceKeyframes(points, oldDuration, newDuration, fps) {
    if (!(oldDuration > 0) || !(newDuration > 0) || oldDuration === newDuration) return;
    const ratio = newDuration / oldDuration;
    for (const point of points) {
        point.time = Math.max(0, Math.round(point.time * ratio * fps) / fps);
    }
}
