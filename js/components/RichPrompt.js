/** Shared rich prompt editor: line clipboard shortcuts, comments and syntax mirror. */

import { isPromptComment } from "../prompt_text.js";

const LINE_CLIPBOARD_TYPE = "application/x-cap-rich-prompt-line";
const INPUT_METHOD_KEYS = new Set(["Control", "Shift", "Alt", "AltGraph", "Meta", "Process", "ModeChange"]);

export function escapeHtml(t) {
    return t.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

const FALLBACK_TEXT_COLOR = "#d4d4d4";

function resolveTextColor(cs) {
    const c = cs?.color ?? "";
    if (!c || c === "transparent" || c === "rgba(0, 0, 0, 0)") {
        return FALLBACK_TEXT_COLOR;
    }
    return c;
}

function applyTextareaOverlayStyle(ta, textColor) {
    ta._capRichTextColor = textColor;
    ta.style.color = "transparent";
    ta.style.webkitTextFillColor = "transparent";
    ta.style.caretColor = textColor;
    ta.style.background = "transparent";
}

function refreshMirrorColors(ta) {
    const m = ta._capMirror;
    if (!m) return;
    const textColor = ta._capRichTextColor || resolveTextColor(getComputedStyle(ta));
    m.style.color = textColor;
}
function formatLineHtml(line) {
    const isComment = isPromptComment(line);
    const content = escapeHtml(line);
    if (isComment) return `<span class="cap-rich-comment" style="opacity:0.4">${content}</span>`;
    return content;
}

export function updateRichPromptMirror(ta) {
    const m = ta?._capMirror;
    if (!m) return;
    m.render(ta);
}

export class RichPrompt extends HTMLElement {
    connectedCallback() {
        this.setAttribute("aria-hidden", "true");
    }

    disconnectedCallback() {
        queueMicrotask(() => {
            if (!this.isConnected && this.textarea?._capMirror === this) {
                detachRichPromptHandler(this.textarea);
            }
        });
    }

    render(ta) {
        if (ta._capInlineEditor) { this.hidden = true; return; }
        this.textarea = ta;
        const m = this;
        syncMirrorLayout(ta);
        const lines = ta.value.split("\n");
        m.innerHTML =
            lines.map(formatLineHtml).join("\n") +
            (ta.value.endsWith("\n") ? "\u200b" : "");
        m.scrollTop = ta.scrollTop;
        m.scrollLeft = ta.scrollLeft;
    }
}

customElements.define("cap-rich-prompt", RichPrompt);

function syncMirrorLayout(ta) {
    const m = ta._capMirror;
    if (!m) return;
    const cs = getComputedStyle(ta);
    const copy = [
        "fontFamily", "fontSize", "fontWeight", "fontStyle",
        "lineHeight", "letterSpacing", "wordSpacing",
        "paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
        "textIndent", "tabSize", "whiteSpace", "wordBreak", "overflowWrap",
        "textAlign", "textTransform", "direction", "fontStretch", "fontVariant",
        "fontKerning", "fontFeatureSettings", "fontVariationSettings", "textRendering",
    ];
    for (const key of copy) m.style[key] = cs[key];
    // Keep mirror borderless: border-box + copied border would shrink wrap width vs textarea.
    m.style.boxSizing = "border-box";
    m.style.border = "none";
    m.style.margin = "0";
    m.style.outline = "none";
    m.style.scrollbarGutter = "auto";
    if (!cs.whiteSpace || cs.whiteSpace === "normal") {
        m.style.whiteSpace = "pre-wrap";
    }
    if (!cs.overflowWrap || cs.overflowWrap === "normal") {
        m.style.overflowWrap = "break-word";
    }
    refreshMirrorColors(ta);

    if (ta._capRichMode === "overlay" || ta._capRichMode === "widget") {
        const contentBox = ta._capMirrorContentBox;
        m.style.top = `${ta.offsetTop + parseFloat(cs.borderTopWidth)}px`;
        m.style.left = `${ta.offsetLeft + parseFloat(cs.borderLeftWidth) + ta.clientLeft - Math.round(parseFloat(cs.borderLeftWidth))}px`;
        // clientWidth/clientHeight round away subpixels and can change line wrapping.
        m.style.width = `${contentBox ? contentBox.width + parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight) : ta.clientWidth}px`;
        m.style.height = `${contentBox ? contentBox.height + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) : ta.clientHeight}px`;
        m.style.right = "";
        m.style.bottom = "";
    }
}

function hasValidMirror(ta) {
    return !!(ta?._capMirror?.isConnected);
}

export function isRichPromptReady(widget) {
    const ta = resolvePromptTextarea(widget);
    if (!ta) return false;
    clearStaleMirror(ta);
    return hasValidMirror(ta);
}

function clearStaleMirror(ta) {
    if (!ta?._capMirror) return;
    if (hasValidMirror(ta)) return;
    ta._capMirrorResizeObs?.disconnect();
    ta._capMirrorResizeObs = null;
    ta._capMirrorObserver?.disconnect();
    ta._capMirrorObserver = null;
    ta._capMirror = null;
}

function applyMirrorSurface(mirror, cs, mode) {
    const bg = cs.backgroundColor;
    const isTransparentBg = !bg || bg === "transparent" || bg === "rgba(0, 0, 0, 0)";
    mirror.style.background = (mode === "overlay" || isTransparentBg) ? "transparent" : bg;
    mirror.style.border = "none";
    mirror.style.borderRadius = mode === "overlay" ? "0" : cs.borderRadius;
}

function ensureMirror(ta, mode) {
    if (!ta.parentNode) return false;
    clearStaleMirror(ta);
    if (hasValidMirror(ta)) return true;

    const cs = getComputedStyle(ta);
    const textColor = resolveTextColor(cs);

    const mirror = document.createElement("cap-rich-prompt");
    mirror.className = "cap-rich-prompt-mirror";
    Object.assign(mirror.style, {
        margin: "0",
        border: "none",
        overflow: "hidden",
        pointerEvents: "none",
        color: textColor,
        whiteSpace: "pre-wrap",
        wordWrap: "break-word",
        overflowWrap: "break-word",
        wordBreak: "break-word",
        boxSizing: "border-box",
    });
    applyMirrorSurface(mirror, cs, mode);

    if (mode === "overlay") {
        const wrap = ta.parentElement;
        wrap.classList.add("cat-prompt-rich-wrap");
        Object.assign(mirror.style, {
            position: "absolute",
            zIndex: "1",
        });
        wrap.insertBefore(mirror, ta);
        Object.assign(ta.style, {
            position: "relative",
            zIndex: "2",
            borderColor: "transparent",
        });
        applyTextareaOverlayStyle(ta, textColor);
    } else {
        const parent = ta.parentNode;
        const pcs = getComputedStyle(parent);
        if (pcs.position === "static") parent.style.position = "relative";
        Object.assign(mirror.style, {
            position: "absolute",
            left: "0",
            top: "0",
            zIndex: "0",
        });
        parent.insertBefore(mirror, ta);
        Object.assign(ta.style, {
            position: "relative",
            zIndex: "1",
        });
        applyTextareaOverlayStyle(ta, textColor);
    }

    ta._capMirror = mirror;
    ta._capMirrorContentBox = null;
    if (!ta._capRichMode) ta._capRichMode = mode;
    syncMirrorLayout(ta);
    if (!ta._capMirrorResizeObs) {
        ta._capMirrorResizeObs = new ResizeObserver(([entry]) => {
            ta._capMirrorContentBox = { width: entry.contentRect.width, height: entry.contentRect.height };
            updateRichPromptMirror(ta);
        });
        // content-box: scrollbar show/hide changes wrap width without border-box resize.
        try {
            ta._capMirrorResizeObs.observe(ta, { box: "content-box" });
        } catch {
            ta._capMirrorResizeObs.observe(ta);
        }
    }
    updateRichPromptMirror(ta);
    return true;
}

function tryEnsureMirror(ta, mode, tries = 0) {
    clearStaleMirror(ta);
    if (hasValidMirror(ta)) return true;
    if (ta.parentNode) return ensureMirror(ta, mode);
    if (tries >= 100) return false;
    setTimeout(() => tryEnsureMirror(ta, mode, tries + 1), 50);
    return false;
}

export function ensureRichPromptMirror(ta, mode = "overlay") {
    if (!ta?.parentNode) return false;
    if (!ta._capRichMode) ta._capRichMode = mode;
    clearStaleMirror(ta);
    if (hasValidMirror(ta)) {
        syncMirrorLayout(ta);
        updateRichPromptMirror(ta);
        return true;
    }
    return ensureMirror(ta, mode);
}

function promptSnapshot(ta) {
    return { value: ta.value, start: ta.selectionStart, end: ta.selectionEnd };
}

function resetPromptHistory(ta) {
    ta._capRichHistory = { undo: [], redo: [], current: promptSnapshot(ta), type: "", time: 0 };
}

function preparePromptEdit(ta) {
    if (!ta._capRichHistory || ta._capRichHistory.current.value !== ta.value) resetPromptHistory(ta);
    const history = ta._capRichHistory;
    if (history.current.start !== ta.selectionStart || history.current.end !== ta.selectionEnd) history.type = "";
    history.current = promptSnapshot(ta);
}

export function undoRichPrompt(ta, redo = false) {
    ta = ta?._capPromptTextarea || ta;
    if (!ta?._capRichAttached) return false;
    if (ta.readOnly || ta.disabled) return true;
    if (ta._capRichHistory?.current.value !== ta.value) resetPromptHistory(ta);
    const history = ta._capRichHistory;
    const from = redo ? history.redo : history.undo;
    if (!from.length) return true;
    const state = from.pop();
    (redo ? history.undo : history.redo).push(promptSnapshot(ta));
    ta.value = state.value;
    ta.setSelectionRange(state.start, state.end);
    history.current = promptSnapshot(ta);
    history.type = "";
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    return true;
}

export function replaceRichPromptRange(ta, text, start = ta.selectionStart, end = ta.selectionEnd, allowProtected = false, inputType = "") {
    if (!allowProtected && ta._capProtectedRanges?.().some(range => start === end
        ? start > range.start && start < range.end
        : start < range.end && end > range.start && (start > range.start || end < range.end))) return;
    if (ta.readOnly || ta.disabled) return;
    ta.focus();
    preparePromptEdit(ta);
    ta._capRichHistory.type = "";
    ta.value = ta.value.slice(0, start) + text + ta.value.slice(end);
    ta.setSelectionRange(start + text.length, start + text.length);
    ta.dispatchEvent(inputType ? new InputEvent("input", { bubbles: true, inputType }) : new Event("input", { bubbles: true }));
    syncPromptWidgetFromTextarea(ta);
    updateRichPromptMirror(ta);
}

export function toggleComment(ta) {
    if (ta.readOnly || ta.disabled) return;
    const text = ta.value;
    const selStart = ta.selectionStart;
    const selEnd = ta.selectionEnd;

    const lineStart = selStart === 0 ? 0 : text.lastIndexOf("\n", selStart - 1) + 1;
    let effEnd = selEnd;
    if (effEnd > selStart && text[effEnd - 1] === "\n") effEnd--;
    let lineEnd = text.indexOf("\n", effEnd);
    if (lineEnd === -1) lineEnd = text.length;

    const region = text.slice(lineStart, lineEnd);
    const lines = region.split("\n");
    const allC = lines.every(isPromptComment);
    const newLines = allC ? lines.map(l => l.replace(/^(\s*)\/\//, "$1")) : lines.map(l => "//" + l);

    replaceRichPromptRange(ta, newLines.join("\n"), lineStart, lineEnd, true);

    const delta = allC ? -2 : 2;
    ta.setSelectionRange(
        Math.max(lineStart, selStart + delta),
        Math.max(lineStart, selEnd + delta * lines.length),
    );
}

function removeRichPromptListeners(ta) {
    if (!ta) return;
    if (ta._capRichBeforeInput) {
        ta.removeEventListener("beforeinput", ta._capRichBeforeInput);
        ta._capRichBeforeInput = null;
    }
    if (ta._capRichOnCopy) {
        ta.removeEventListener("copy", ta._capRichOnCopy, true);
        ta._capRichOnCopy = null;
    }
    if (ta._capRichOnInput) {
        ta.removeEventListener("input", ta._capRichOnInput);
        ta._capRichOnInput = null;
    }
    if (ta._capRichOnScroll) {
        ta.removeEventListener("scroll", ta._capRichOnScroll);
        ta._capRichOnScroll = null;
    }
    if (ta._capRichOnPaste) {
        ta.removeEventListener("paste", ta._capRichOnPaste, true);
        ta._capRichOnPaste = null;
    }
    if (ta._capRichOnChange) {
        ta.removeEventListener("change", ta._capRichOnChange);
        ta._capRichOnChange = null;
    }
    if (ta._capRichOnBlur) {
        ta.removeEventListener("blur", ta._capRichOnBlur);
        ta._capRichOnBlur = null;
    }
}

function bindRichPromptListeners(ta) {
    removeRichPromptListeners(ta);

    const onInput = (event) => {
        const history = ta._capRichHistory;
        if (history.current.value !== ta.value) {
            const type = event.type === "input" ? event.inputType : "";
            const now = Date.now();
            const grouped = ["insertText", "insertCompositionText", "deleteContentBackward", "deleteContentForward"].includes(type)
                && history.type === type && now - history.time < 750;
            if (!grouped) {
                history.undo.push(history.current);
                if (history.undo.length > 100) history.undo.shift();
            }
            history.redo.length = 0;
            history.current = promptSnapshot(ta);
            history.type = type || "";
            history.time = now;
        }
        syncPromptWidgetFromTextarea(ta);
        updateRichPromptMirror(ta);
    };
    const onScroll = () => {
        syncMirrorLayout(ta);
        if (!ta._capMirror) return;
        ta._capMirror.scrollTop = ta.scrollTop;
        ta._capMirror.scrollLeft = ta.scrollLeft;
    };
    const onCopy = (e) => {
        if (!ta.classList.contains("cap-rich-active") || ta.selectionStart !== ta.selectionEnd || !e.clipboardData) return;
        const cursor = ta.selectionStart;
        const start = cursor === 0 ? 0 : ta.value.lastIndexOf("\n", cursor - 1) + 1;
        const next = ta.value.indexOf("\n", cursor);
        const end = next < 0 ? ta.value.length : next;
        e.clipboardData.setData("text/plain", ta.value.slice(start, end) + "\n");
        e.clipboardData.setData(LINE_CLIPBOARD_TYPE, "1");
        e.preventDefault();
        e.stopImmediatePropagation();
    };
    const onPaste = (e) => {
        if (ta.readOnly || ta.disabled) return;
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation?.();
        if (ta._capRichPasting) return;
        ta._capRichPasting = true;
        try {
            const clipboard = e.clipboardData || window.clipboardData;
            let txt = clipboard?.getData("text/plain") ?? "";
            if (!txt) return;
            txt = txt.replace(/\r\n?/g, "\n");
            let s = ta.selectionStart;
            let end = ta.selectionEnd;
            if (s === end && ta.classList.contains("cap-rich-active") && clipboard.getData(LINE_CLIPBOARD_TYPE) === "1") {
                const next = ta.value.indexOf("\n", s);
                s = end = next < 0 ? ta.value.length : next;
                txt = "\n" + txt.replace(/\n$/, "");
            }
            replaceRichPromptRange(ta, txt, s, end);
        } finally {
            ta._capRichPasting = false;
        }
    };

    ta._capRichBeforeInput = event => {
        if (event.inputType === "historyUndo" || event.inputType === "historyRedo") {
            event.preventDefault();
            undoRichPrompt(ta, event.inputType === "historyRedo");
        } else {
            preparePromptEdit(ta);
        }
    };
    ta.addEventListener("beforeinput", ta._capRichBeforeInput);
    ta._capRichOnInput = onInput;
    ta._capRichOnCopy = onCopy;
    ta._capRichOnScroll = onScroll;
    ta._capRichOnPaste = onPaste;
    ta._capRichOnChange = onInput;
    ta._capRichOnBlur = onInput;
    ta.addEventListener("input", onInput);
    ta.addEventListener("copy", onCopy, true);
    ta.addEventListener("scroll", onScroll);
    ta.addEventListener("paste", onPaste, true);
    ta.addEventListener("change", onInput);
    ta.addEventListener("blur", onInput);
}

export function detachRichPromptHandler(ta) {
    if (!ta) return;
    removeRichPromptListeners(ta);
    ta._capRichPasting = false;
    if (ta._capMirrorResizeObs) {
        ta._capMirrorResizeObs.disconnect();
        ta._capMirrorResizeObs = null;
    }
    ta._capMirrorObserver?.disconnect();
    ta._capMirrorObserver = null;
    ta._capMirror?.remove();
    ta._capMirror = null;
    ta.parentElement?.classList.remove("cat-prompt-rich-wrap");
    if (ta._capRichOnKey) {
        ta.removeEventListener("keydown", ta._capRichOnKey);
        window.removeEventListener("keydown", ta._capRichOnKey, true);
        window.removeEventListener("keyup", ta._capRichOnKey, true);
        ta._capRichOnKey = null;
    }
    ta._capRichAttached = false;
    ta._capRichHistory = null;
    ta._capRichMode = null;
    ta.classList.remove("cap-rich-active");
    ta.style.color = "";
    ta.style.caretColor = "";
    ta.style.background = "";
    ta.style.borderColor = "";
    ta.style.position = "";
    ta.style.zIndex = "";
    ta.style.webkitTextFillColor = "";
}

export function syncRichPromptEnabled(ta, enabled) {
    if (!ta) return;
    const mode = ta._capRichMode || "overlay";
    if (enabled) ensureRichPromptMirror(ta, mode);

    clearStaleMirror(ta);
    if (!hasValidMirror(ta)) {
        ta.classList.remove("cap-rich-active");
        return;
    }

    ta.classList.toggle("cap-rich-active", !!enabled);
    ta.style.caretColor = enabled ? "#cbd5e0" : "";
    if (mode === "overlay") {
        ta.style.background = "transparent";
        ta.style.borderColor = enabled ? "transparent" : "";
    }
    syncMirrorLayout(ta);
    updateRichPromptMirror(ta);
}

export function setRichPromptValue(ta, value, enabled = true) {
    if (!ta) return;
    const mode = ta._capRichMode || "overlay";
    if (ta.value !== (value ?? "")) {
        ta.value = value ?? "";
        resetPromptHistory(ta);
    }
    if (enabled) {
        ensureRichPromptMirror(ta, mode);
        syncRichPromptEnabled(ta, true);
    } else {
        syncRichPromptEnabled(ta, false);
        updateRichPromptMirror(ta);
    }
}

export function attachRichPromptHandler(ta, { mode = "widget" } = {}) {
    if (!ta) return;
    ta._capRichMode = mode;
    if (!ta._capRichHistory) resetPromptHistory(ta);

    const onKey = (e) => {
        if (!ta.isConnected) {
            detachRichPromptHandler(ta);
            return;
        }
        const mod = e.ctrlKey || e.metaKey;
        const ime = e.isComposing || e.keyCode === 229 || INPUT_METHOD_KEYS.has(e.key)
            || (mod && (e.code === "Space" || e.key === " "));
        if (!ime && (!mod || e.type === "keyup")) return;
        const fromTa = e.target === ta || e.currentTarget === ta || document.activeElement === ta
            || e.composedPath().includes(ta._capInlineEditor || ta);
        if (!fromTa) return;

        // Keep IME presses and releases away from canvas shortcuts without
        // cancelling the system's language switch or the editor's composition.
        if (ime) {
            e.stopImmediatePropagation();
            return;
        }

        const key = (e.code?.startsWith("Key") ? e.code.slice(3) : e.key).toLowerCase();
        if (!e.altKey && (key === "z" || key === "y")) {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation?.();
            undoRichPrompt(ta, key === "y" || e.shiftKey);
            return;
        }
        if (!e.altKey && (e.key === "/" || e.code === "Slash" || e.code === "NumpadDivide")) {
            e.preventDefault();
            e.stopPropagation();
            e.stopImmediatePropagation?.();
            toggleComment(ta);
        }
    };
    if (!ta._capRichOnKey) {
        ta._capRichOnKey = onKey;
        ta.addEventListener("keydown", onKey);
        window.addEventListener("keydown", onKey, true);
        window.addEventListener("keyup", onKey, true);
    }

    bindRichPromptListeners(ta);
    ta._capRichAttached = true;

    clearStaleMirror(ta);
    if (ta.parentNode) ensureMirror(ta, mode);
    else tryEnsureMirror(ta, mode);
}

export function resolvePromptTextarea(widget) {
    if (!widget) return null;
    const direct = widget.inputEl ?? widget.element;
    if (direct instanceof HTMLTextAreaElement) return direct;
    return direct?.querySelector?.("textarea.comfy-multiline-input")
        ?? direct?.querySelector?.("textarea")
        ?? null;
}

export function syncPromptWidgetFromTextarea(ta) {
    const widget = ta?._capBoundWidget;
    if (!widget || !("value" in widget)) return;
    if (widget.value !== ta.value) widget.value = ta.value;
}

export function syncTextareaFromPromptWidget(widget) {
    const ta = resolvePromptTextarea(widget);
    if (!ta || widget?.value == null) return;
    const saved = widget.value;
    if (typeof saved !== "string") return;
    if (ta.value !== saved) {
        ta.value = saved;
        resetPromptHistory(ta);
        updateRichPromptMirror(ta);
    }
}

export function bindRichPromptWidget(widget, { mode = "widget" } = {}) {
    const ta = resolvePromptTextarea(widget);
    if (!ta) return false;
    clearStaleMirror(ta);
    if (!ta._capRichAttached) attachRichPromptHandler(ta, { mode });
    else if (!hasValidMirror(ta)) tryEnsureMirror(ta, mode);
    else {
        syncMirrorLayout(ta);
        updateRichPromptMirror(ta);
    }
    return hasValidMirror(ta);
}
