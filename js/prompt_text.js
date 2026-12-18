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

// Before schema 5, the Clip strip itself supplied generation references.
export function restoreClipMentions(project) {
    const media = new Map(project.media.map(row => [row.id, row]));
    const names = new Set();
    const ambiguous = new Set();
    for (const row of media.values()) {
        const name = String(row.name || "").trim();
        if (names.has(name)) ambiguous.add(name);
        names.add(name);
    }
    for (const track of project.tracks) {
        if (!track || !["director", "visual", "image"].includes(track.type || "visual")) continue;
        for (const clip of track.clips || []) {
            if (!clip) continue;
            const ids = (clip.media_ids || []).filter((id, i) => media.has(id) && clip.media_enabled?.[i] !== false);
            if (!ids.length || !clip.prompt_includes.includes("clip")) continue;
            const fields = [[clip, "prompt"]];
            for (const point of clip.keyframes?.points || []) {
                if (point.description?.trim()) fields.push([point, "description"]);
            }
            const texts = fields.map(([row, key]) => row[key]);
            if (clip.use_prepend_prompt) texts.push(project.settings.prepend_prompt);
            if (clip.use_append_prompt) texts.push(project.settings.append_prompt);
            const text = texts.join("\n");
            const assets = [...names].filter(name => text.includes("@" + name)).map(name => ({name}));
            // Commented references must stay disabled.
            const mentioned = new Set(assetMentionRanges(text, assets).map(range => range.assets[0].name));
            const missing = new Map();
            const slots = {image: [], video: [], audio: []};
            for (const id of ids) {
                const row = media.get(id);
                const name = String(row.name || "").trim();
                slots[row.kind].push(id);
                if (name && !ambiguous.has(name) && !mentioned.has(name)) missing.set(id, "@" + name);
            }
            if (!missing.size) continue;
            for (const [row, key] of fields) row[key] = restorePromptSlots(row[key] || "", clip, slots, missing);
            clip.prompt_media_ids = [...new Set([...(clip.prompt_media_ids || []), ...missing.keys()])];
        }
    }
}

function restorePromptSlots(text, clip, slots, missing) {
    const remaining = new Map(missing);
    const bernini = clip.agent === "Bernini";
    const pattern = bernini ? /(?<![a-z0-9_@])image(\d+)(?![a-z0-9_])/gi
        : clip.clip_role === "first_last"
            ? /<(Picture|Video|Audio)\s+(\d+)>|(?<![a-z0-9_@<])Picture\s+(\d+)(?![a-z0-9_>])/gi
            : /<(Picture|Video|Audio)\s+(\d+)>/gi;
    const lines = text.split(/(?<=\n)/).map(line => {
        if (isPromptComment(line)) return line;
        return line.replace(pattern, (token, ...args) => {
            const kind = bernini ? "picture" : (args[0] || "Picture").toLowerCase();
            const index = bernini ? Number(args[0]) : Number(args[1] || args[2]) - 1;
            const id = slots[kind === "picture" ? "image" : kind][index];
            if (!missing.has(id)) return token;
            remaining.delete(id);
            const offset = args.at(-2);
            const before = /[a-z0-9_@]/i.test(line[offset - 1] || "") ? " " : "";
            const after = /^[\p{L}\p{N}_]/u.test(line.slice(offset + token.length)) ? " " : "";
            return before + missing.get(id) + after;
        });
    });
    let result = lines.join("");
    if (remaining.size && result && !result.endsWith("\n")) result += "\n";
    return result + [...remaining.values()].join("\n");
}
