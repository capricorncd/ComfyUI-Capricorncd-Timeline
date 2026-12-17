import { Button } from "./Button.js";
import { iconHtml } from "../cap_icons.js";

/** The caller supplies the full text, including paths resolved asynchronously. */
class CopyButton extends Button {
    connectedCallback() {
        this.setAttribute("size", "small");
        this.setAttribute("shape", "square");
        this._label = this.getAttribute("aria-label");
        this._feedback(false);
    }

    disconnectedCallback() {
        clearTimeout(this._reset);
        this._feedback(false);
    }

    _feedback(copied) {
        this.title = copied ? this.getAttribute("copied-label") : this._label;
        this.setAttribute("aria-label", this.title);
        this.innerHTML = iconHtml(copied ? "check" : "copy", 12);
        if (copied) this.setAttribute("variant", "success");
        else this.removeAttribute("variant");
    }

    async copy(text) {
        clearTimeout(this._reset);
        this._feedback(false);
        await navigator.clipboard.writeText(text);
        this._feedback(true);
        this._reset = setTimeout(() => this._feedback(false), 1200);
    }
}

if (!customElements.get("cap-copy-button")) customElements.define("cap-copy-button", CopyButton);
