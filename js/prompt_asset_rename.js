export function normalizeAssetName(name) {
    return name.trim().replace(/[^\p{L}\p{M}\p{N}_]+/gu, '_');
}

/** All media kinds share the same @name lookup. Only allocate names for new assets. */
export function uniqueAssetName(name, media) {
    const base = normalizeAssetName(name) || '_';
    const used = new Set(media.map(row => row.name?.trim()));
    let candidate = base;
    for (let suffix = 2; used.has(candidate); suffix++) candidate = `${base}_${suffix}`;
    return candidate;
}

export function renameAssetMentions(text, oldName, newName, names = []) {
    if (typeof text !== 'string' || !oldName || oldName === newName) return text;
    const escape = value => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const alternatives = [...new Set([oldName, ...names].filter(Boolean))].sort((a, b) => b.length - a.length);
    const pattern = new RegExp('(?<![A-Za-z0-9_@])@(' + alternatives.map(escape).join('|') + ')(?![\\p{L}\\p{N}_])', 'gu');
    return text.replace(pattern, (match, name) => name === oldName ? '@' + newName : match);
}
