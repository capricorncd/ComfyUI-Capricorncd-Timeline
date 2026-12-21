import {bindTabNavigation} from './TabButton.js';
import './FormControls.js';
import {iconHtml} from '../cap_icons.js';
import {t as T} from '../i18n/timeline_editor.js';

/** The editor supplies categories and results. Browsing never changes project data. */
class LibraryBrowser extends HTMLElement {
    constructor() {
        super();
        const root = this.attachShadow({mode: 'open'});
        root.innerHTML = `<style>
            :host { display: grid; grid-template-columns: max-content minmax(0, 1fr); flex: 1; min-height: 0; }
            .groups { display: flex; flex-direction: column; gap: 6px; overflow-y: auto; min-height: 0;
                min-width: 59px; max-width: 7em; padding: 6px; border-right: 1px solid var(--cat-border-soft);
                scrollbar-width: thin; }
            cap-tab-button { flex: none; }
            .content { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
            .toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; padding: 6px;
                border-bottom: 1px solid var(--cat-border-soft); }
            cap-input { flex: 1 1 66px; }
        </style>
        <div class="groups" role="tablist" aria-orientation="vertical"></div>
        <div class="content" role="tabpanel" id="results">
            <div class="toolbar">
                <cap-input size="small" clear-label="${T('clear_btn')}"><input type="text" role="searchbox"></cap-input>
                <cap-button size="small" shape="square" title="${T('preset_favorites')}" aria-label="${T('preset_favorites')}">${iconHtml('star', 14)}</cap-button>
                <slot name="tools"></slot>
            </div>
            <slot></slot>
        </div>`;
        this.tabs = root.querySelector('.groups');
        this.panel = root.querySelector('.content');
        this.search = root.querySelector('cap-input');
        this.favorites = root.querySelector('cap-button');
        this.search.addEventListener('input', () => this._change());
        this.favorites.addEventListener('click', () => {
            this.favorites.setAttribute('aria-pressed', String(this.favorites.getAttribute('aria-pressed') !== 'true'));
            this._change();
        });
        bindTabNavigation(this.tabs);
    }

    configure(category, groups, {group = 'all', query = '', favoritesOnly = false} = {}) {
        if (this.category !== category) {
            this.category = category;
            this.tabs.setAttribute('aria-label', T('library_' + category));
            this.tabs.replaceChildren();
            for (const [id, key] of Object.entries({all: 'library_all', ...groups})) {
                const tab = document.createElement('cap-tab-button');
                tab.setAttribute('variant', 'tab-button');
                tab.setAttribute('size', 'small');
                tab.setAttribute('truncate', '');
                tab.setAttribute('aria-controls', 'results');
                tab.dataset.group = id;
                tab.title = tab.textContent = T(key);
                tab.addEventListener('click', () => this.selectGroup(id));
                this.tabs.append(tab);
            }
            const input = this.search.control;
            input.placeholder = T('library_search');
            input.setAttribute('aria-label', T('library_search') + ' · ' + T('library_' + category));
            this.favorites.hidden = category === 'media';
            this._markGroup(group);
            this.tabs.querySelector('[aria-selected="true"]')?.scrollIntoView({block: 'nearest', container: 'nearest'});
        } else if (this.group !== group) {
            this._markGroup(group);
        }
        if (this.search.value !== query) this.search.value = query;
        this.favorites.setAttribute('aria-pressed', String(favoritesOnly));
    }

    _markGroup(group) {
        this.group = group;
        for (const tab of this.tabs.children) {
            const active = tab.dataset.group === group;
            tab.setAttribute('aria-selected', String(active));
            tab.tabIndex = active ? 0 : -1;
            if (active) this.panel.setAttribute('aria-label', tab.title);
        }
    }

    selectGroup(group) {
        if (this.group === group) return;
        this._markGroup(group);
        this._change();
    }

    focusFavorites() { this.favorites.focus(); }

    _change() {
        const detail = {group: this.group, query: this.search.value, favoritesOnly: this.favorites.getAttribute('aria-pressed') === 'true'};
        this.dispatchEvent(new CustomEvent('library-change', {detail}));
    }
}

if (!customElements.get('cap-library-browser')) customElements.define('cap-library-browser', LibraryBrowser);
