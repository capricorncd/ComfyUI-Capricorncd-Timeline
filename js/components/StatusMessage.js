import './Button.js';
import { iconHtml } from '../cap_icons.js';

/** Shared status panel. Content is plain text; presentation stays inside Shadow DOM. */
export class StatusMessage extends HTMLElement {
    constructor() {
        super();
        this.attachShadow({ mode: "open" }).innerHTML = `
            <style>
                :host { display: block; min-width: 0; white-space: normal; }
                :host([hidden]), :host(:empty) { display: none; }
                :host([toast]) {
                    position: fixed;
                    top: 16px;
                    left: 50%;
                    transform: translateX(-50%);
                    width: max-content;
                    max-width: min(520px, calc(100vw - 32px));
                    z-index: 2147483647;
                    --cap-status-max-height: min(240px, 40vh);
                }
                :host([toast]) .panel {
                    border-radius: 8px;
                    box-shadow: var(--cat-dialog-shadow, 0 6px 24px #0004);
                }
                .panel {
                    position: relative;
                    box-sizing: border-box;
                    font-family: inherit;
                    font-size: calc(var(--cat-font-size, 1rem) * 0.857143);
                    line-height: 1.4;
                    color: var(--cat-text, #e2e8f0);
                    padding: 8px 10px;
                    border-radius: 4px;
                    background: var(--cat-raised, #24343a);
                    border: 1px solid var(--cat-border, #344950);
                    white-space: pre-wrap;
                    overflow-wrap: anywhere;
                }
                .message { max-height: var(--cap-status-max-height, none); overflow-y: auto; }
                .close { display: none; position: absolute; top: 6px; right: 6px; }
                :host([closable]) .close { display: inline-flex; }
                :host([closable]) .panel { padding-right: 38px; }
                .actions { display: none; margin-top: 8px; justify-content: flex-end; }
                :host([copyable]) .actions { display: flex; }
                :host([state="success"]) .panel {
                    color: #bbf7d0;
                    border-color: #166534;
                    background: #0f1a14;
                }
                :host([state="error"]) .panel {
                    color: #fecaca;
                    border-color: #7f1d1d;
                    background: #1f1216;
                }
                :host([state="warning"]) .panel {
                    color: #fde68a;
                    border-color: #a16207;
                    background: #241c0e;
                }
                :host([inline][state="error"]) .panel {
                    padding: 0;
                    border: none;
                    background: none;
                    color: var(--cat-danger, #ff8795);
                    font-size: inherit;
                }
            </style>
            <div class="panel" role="status" aria-live="polite" aria-atomic="true"><div class="message"><slot></slot></div><div class="actions"><cap-button shape="square" size="small"></cap-button></div><cap-button class="close" variant="ghost" shape="square" size="small">${iconHtml('close', 14)}</cap-button></div>
        `;
        this.copyButton = this.shadowRoot.querySelector('cap-button');
        this.closeButton = this.shadowRoot.querySelector('.close');
        this.closeButton.addEventListener('click', () => {
            clearTimeout(this._dismissTimer);
            this.setAttribute('dismissed', '');
            this.hidden = true;
            this.dispatchEvent(new CustomEvent('dismiss', { bubbles: true, composed: true }));
        });
        this.copyButton.addEventListener('click', async () => {
            this.copyButton.disabled = true;
            try {
                await navigator.clipboard.writeText(this.textContent);
                this._setCopyState('success');
                this._copyResetTimer = setTimeout(() => this._setCopyState(), 1200);
            } catch {
                this._setCopyState('error');
            } finally {
                this.copyButton.disabled = false;
            }
        });
    }

    connectedCallback() {
        this._setCopyState();
        this.closeButton.setAttribute('aria-label', this.getAttribute('close-label') || 'Close');
        this.closeButton.title = this.getAttribute('close-label') || 'Close';
    }

    disconnectedCallback() {
        clearTimeout(this._copyResetTimer);
        clearTimeout(this._dismissTimer);
    }

    _setCopyState(state) {
        clearTimeout(this._copyResetTimer);
        const label = state === 'success' ? this.getAttribute('copied-label') || 'Copied'
            : state === 'error' ? this.getAttribute('copy-failed-label') || 'Copy failed'
                : this.getAttribute('copy-label') || 'Copy message';
        this.copyButton.title = label;
        this.copyButton.setAttribute('aria-label', label);
        this.copyButton.innerHTML = iconHtml(state === 'success' ? 'check' : 'copy', 12);
        if (state) this.copyButton.setAttribute('variant', state === 'success' ? 'success' : 'danger');
        else this.copyButton.removeAttribute('variant');
    }

    setStatus(text, state = "info") {
        clearTimeout(this._dismissTimer);
        this.removeAttribute('dismissed');
        this.textContent = String(text ?? "");
        this.setAttribute("state", ["success", "error", "warning"].includes(state) ? state : "info");
        this.hidden = !this.textContent;
        this._setCopyState();
        if (this.hasAttribute('toast') && this.textContent && !['error', 'warning'].includes(state)) {
            this._dismissTimer = setTimeout(() => { this.hidden = true; }, 3500);
        }
    }
}

if (!customElements.get("cap-status-message")) {
    customElements.define("cap-status-message", StatusMessage);
}
