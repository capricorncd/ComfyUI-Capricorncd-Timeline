import {assetMentionRanges, stripPromptComments} from '../prompt_text.js';

// Saved projects retain commented mentions. Only the run copy drops disabled references.
export function syncPromptMediaIds(project, activeOnly = false) {
    const catalog = project.media || [];
    const assets = catalog.map(row => ({id: row.id, name: row.name || String(row.file || '').split(/[\\/]/).pop()}));
    const byId = new Map(catalog.map(row => [row.id, row]));
    for (const track of project.tracks || []) for (const clip of track.clips || []) {
        if (track.type && track.type !== 'director') continue;
        const texts = [];
        if (!activeOnly || !clip.prompt_includes || clip.prompt_includes.includes('clip')) {
            texts.push(clip.prompt);
            for (const point of clip.keyframes?.points || []) texts.push(point.description);
            for (const id of clip.media_ids || []) {
                for (const point of byId.get(id)?.video_shots?.points || []) texts.push(point.description);
            }
        }
        for (const key of ['prepend_prompt', 'append_prompt']) {
            if (clip['use_' + key] !== false) texts.push(project.settings?.[key]);
        }
        const raw = texts.join('\n');
        const text = activeOnly ? stripPromptComments(raw) : raw;
        if (!text.includes('@')) {
            clip.prompt_media_ids = [];
            continue;
        }
        const ranges = assetMentionRanges(text, assets.filter(asset => text.includes('@' + asset.name)));
        const ids = new Set(ranges.flatMap(range => range.assets.map(asset => asset.id)));
        clip.prompt_media_ids = assets.filter(asset => ids.has(asset.id)
            && (!activeOnly || clip.media_enabled?.[clip.media_ids?.indexOf(asset.id)] !== false)).map(asset => asset.id);
    }
}

export function cleanRunPrompts(project, generation) {
    const result = structuredClone(project);
    const request = generation ? structuredClone(generation) : generation;
    syncPromptMediaIds(result, true);
    const cleanFields = (row, keys) => {
        for (const key of keys) if (typeof row?.[key] === 'string') row[key] = stripPromptComments(row[key]);
    };
    for (const track of result.tracks || []) for (const clip of track.clips || []) {
        cleanFields(clip, ['prompt', 'style_prompt', 'speech_prompt']);
        for (const point of clip.keyframes?.points || []) cleanFields(point, ['description']);
        for (const skill of clip.prompt_skills || []) cleanFields(skill, ['text']);
    }
    cleanFields(result.settings, ['global_prompt', 'style_prompt', 'prepend_prompt', 'append_prompt', 'negative_prompt', 'non_diegetic_music']);
    for (const media of result.media || []) {
        cleanFields(media, ['prompt', 'setting_description']);
        for (const point of media.video_shots?.points || []) cleanFields(point, ['description']);
    }
    for (const run of request?.keyframe_runs || []) for (const interval of run.intervals || []) {
        const hadPrompt = interval.prompt?.trim();
        cleanFields(interval, ['prompt']);
        // A commented-out keyframe must not fall back to the Clip's active @mentions.
        if (hadPrompt && !interval.prompt.trim()) interval.use_clip_prompt = false;
    }
    return {project: result, generation: request};
}
