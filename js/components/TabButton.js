import { Button } from "./Button.js";

/** A tab retains native keyboard activation and shares the button presentation. */
export class TabButton extends Button {
    constructor() {
        super();
        this._button.setAttribute("role", "tab");
    }
}

if (!customElements.get("cap-tab-button")) {
    customElements.define("cap-tab-button", TabButton);
}

/** Navigate the current set of tabs, including groups replaced after a library switch. */
export function bindTabNavigation(list) {
    const vertical = list.getAttribute("aria-orientation") === "vertical";
    const previous = vertical ? "ArrowUp" : "ArrowLeft", next = vertical ? "ArrowDown" : "ArrowRight";
    list.addEventListener("keydown", event => {
        if (![previous, next, "Home", "End"].includes(event.key)) return;
        const tabs = [...list.querySelectorAll("cap-tab-button:not([hidden]):not([disabled])")];
        const index = tabs.indexOf(event.target.closest("cap-tab-button"));
        if (index < 0) return;
        event.preventDefault();
        event.stopPropagation();
        const target = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1
            : (index + (event.key === next ? 1 : -1) + tabs.length) % tabs.length;
        tabs[target].click();
        tabs[target].focus();
    });
}
