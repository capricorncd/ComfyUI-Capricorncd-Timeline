export const SUBJECT_LINE = /^\s*(?:subject_definitions\s*[:：]\s*)?(?:[-*•]\s*)?<Subject\s+\d+>\s*(?:[:：]|来自|from\b|@)/i;
export const NEXT_MENTION = /(?<![A-Za-z0-9_@])@(?=\S)/;

export function isPromptComment(line) {
    return line.trimStart().startsWith("//");
}

export function stripPromptComments(text) {
    return String(text ?? "").replace(/\r\n?/g, "\n").split("\n")
        .filter(line => !isPromptComment(line)).join("\n");
}
