export const SUBJECT_LINE = /^\s*(?:subject_definitions\s*[:：]\s*)?(?:[-*•]\s*)?<Subject\s+\d+>\s*(?:[:：]|来自|from\b|@)/i;
export const NEXT_MENTION = /(?<![A-Za-z0-9_@])@(?=\S)/;

export function isPromptComment(line) {
    return line.trimStart().startsWith("//");
}

export function stripPromptComments(text) {
    return String(text ?? "").replace(/\r\n?/g, "\n").split("\n")
        .filter(line => !isPromptComment(line)).join("\n");
}

export function assetMentionRanges(value, assets) {
    const names = [...new Set(assets.map(asset => asset.name).filter(Boolean))].sort((a, b) => b.length - a.length);
    if (!names.length) return [];
    const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const pattern = new RegExp('(?<![A-Za-z0-9_@])@(' + names.map(escape).join('|') + ')(?![\\p{L}\\p{N}_])', 'gu');
    return [...value.matchAll(pattern)].map(match => ({start: match.index, end: match.index + match[0].length,
        assets: assets.filter(asset => asset.name === match[1])}));
}
