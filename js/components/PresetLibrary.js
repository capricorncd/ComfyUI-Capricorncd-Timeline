import './Button.js';
import './FormControls.js';
import {iconHtml} from '../cap_icons.js';

class PresetLibrary extends HTMLElement {
    constructor() {
        super();
        const root = this.attachShadow({mode: 'open'});
        root.innerHTML = `<style>
            :host { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; }
            [hidden] { display: none !important; }
            .toolbar { display: flex; flex: none; flex-wrap: wrap; align-items: center; gap: 6px; padding: 4px 10px; }
            cap-input { flex: 1 1 8em; }
            .list { overflow-y: auto; min-height: 0; }
            .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 96px), 1fr)); }
            .card { display: grid; gap: 5px; min-width: 0; padding: 10px; cursor: pointer; color: var(--cat-text); font-size: calc(var(--cat-font-size, 1rem) * .857143); }
            .thumb { position: relative; }
            .thumb :is(img, canvas) { display: block; width: 100%; aspect-ratio: 1; object-fit: contain; border-radius: 6px; }
            .thumb canvas { background: #30343d; }
            .actions { position: absolute; right: 4px; bottom: 4px; display: flex; gap: 4px; }
            @media (hover: hover) {
                .card:not(:hover):not(:focus-within) .actions { opacity: 0; pointer-events: none; }
            }
            .name { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
            :host([data-category="filters"]) .card { align-content: start; }
            :host([data-category="filters"]) .name { white-space: normal; overflow-wrap: anywhere; }
            .empty { padding: 8px 10px; color: var(--cat-muted); }
        </style>
        <div class="toolbar"><cap-input size="small" hidden><input type="search"></cap-input><cap-button data-filter></cap-button><slot name="tools"></slot></div>
        <slot name="status"></slot><div class="list"><div class="grid"></div><div class="empty" role="status" hidden></div></div>`;
        this.filter = root.querySelector('[data-filter]');
        this.search = root.querySelector('input');
        this.grid = root.querySelector('.grid');
        this.empty = root.querySelector('.empty');
        this.search.addEventListener('input', () => {
            this.updateList();
            this.emit('preset-search', this.search.value);
        });
        this.filter.addEventListener('click', () => {
            this.favoritesOnly = !this.favoritesOnly;
            this.updateList();
            this.emit('preset-filter', this.favoritesOnly);
        });
    }

    setPresets(rows, {favoritesOnly, filterLabel, favoriteLabel, addLabel, emptyLabel, searchLabel, searchQuery = '', noMatchesLabel}) {
        this.favoritesOnly = favoritesOnly;
        this.search.parentElement.hidden = !searchLabel;
        if (this.search.value !== searchQuery) this.search.value = searchQuery;
        this.filter.innerHTML = iconHtml('star', 14);
        this.filter.title = filterLabel;
        this.filter.setAttribute('aria-label', filterLabel);
        if (searchLabel) {
            this.search.placeholder = searchLabel;
            this.search.setAttribute('aria-label', searchLabel);
            this.filter.setAttribute('shape', 'square');
        } else {
            this.filter.removeAttribute('shape');
            this.filter.append(document.createTextNode(filterLabel));
        }
        this.emptyLabel = emptyLabel;
        this.noMatchesLabel = noMatchesLabel;
        this.grid.replaceChildren();
        for (const {id, name, thumbnail, favorite} of rows) {
            const card = document.createElement('div');
            card.className = 'card';
            card.title = name;
            card.innerHTML = `<div class="thumb"><span class="actions">
                <cap-button shape="circle" size="small" variant="thumbnail" data-favorite>${iconHtml('star', 14)}</cap-button>
                <cap-button shape="circle" size="small" variant="thumbnail" data-add>${iconHtml('plus', 14)}</cap-button>
            </span></div><span class="name"></span>`;
            card.querySelector('.thumb').prepend(thumbnail);
            card.querySelector('.name').textContent = name;
            const star = card.querySelector('[data-favorite]');
            const add = card.querySelector('[data-add]');
            star.title = add.title = name;
            star.setAttribute('aria-label', favoriteLabel + ' · ' + name);
            add.setAttribute('aria-label', addLabel + ' · ' + name);
            star.setAttribute('aria-pressed', String(favorite));
            star.addEventListener('click', event => {
                event.stopPropagation();
                const selected = star.getAttribute('aria-pressed') !== 'true';
                star.setAttribute('aria-pressed', String(selected));
                this.emit('preset-favorite', {id, selected});
                if (this.favoritesOnly) {
                    this.emit('preset-preview', {id, active: false});
                    this.updateList();
                    this.filter.focus();
                }
            });
            card.addEventListener('click', () => this.emit('preset-add', id));
            const preview = active => this.emit('preset-preview', {id, active});
            card.addEventListener('pointerenter', () => preview(true));
            card.addEventListener('pointerleave', () => preview(false));
            card.addEventListener('focusin', () => preview(true));
            card.addEventListener('focusout', event => {
                if (!card.contains(event.relatedTarget)) preview(false);
            });
            this.grid.append(card);
        }
        this.updateList();
    }

    updateList() {
        this.filter.setAttribute('aria-pressed', String(this.favoritesOnly));
        const query = this.search.value.trim().toLowerCase();
        for (const card of this.grid.children) {
            card.hidden = (this.favoritesOnly && card.querySelector('[data-favorite]').getAttribute('aria-pressed') !== 'true')
                || (query !== '' && !card.title.toLowerCase().includes(query));
        }
        this.empty.hidden = (!this.favoritesOnly && !query) || !!this.grid.querySelector('.card:not([hidden])');
        this.empty.textContent = query ? this.noMatchesLabel : this.emptyLabel;
    }

    emit(type, detail) {
        this.dispatchEvent(new CustomEvent(type, {detail}));
    }
}

if (!customElements.get('cap-preset-library')) customElements.define('cap-preset-library', PresetLibrary);
