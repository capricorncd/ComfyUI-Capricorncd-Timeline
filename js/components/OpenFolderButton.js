import { Button } from "./Button.js";
import { iconHtml } from "../cap_icons.js";

class OpenFolderButton extends Button {
    constructor() {
        super();
        this._button.innerHTML = iconHtml("folder") + iconHtml("folderOpen");
        const style = document.createElement("style");
        style.textContent = `
            svg { pointer-events: none; }
            button:hover > svg:first-child, button:not(:hover) > svg:last-child { display: none; }
        `;
        this.shadowRoot.append(style);
        this.addEventListener("pointerdown", event => event.stopPropagation());
    }

    connectedCallback() {
        this.setAttribute("size", "small");
        this.setAttribute("shape", "square");
        this.setAttribute("variant", "primary");
    }

    attributeChangedCallback(name) {
        super.attributeChangedCallback(name);
        if (name === "aria-label") this.title = this.getAttribute(name) ?? "";
    }
}

if (!customElements.get("cap-open-folder-button")) {
    customElements.define("cap-open-folder-button", OpenFolderButton);
}
