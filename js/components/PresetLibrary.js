import './Button.js';
import {iconHtml} from '../cap_icons.js';

class PresetLibrary extends HTMLElement {
    constructor() {
        super();
        const root = this.attachShadow({mode: 'open'});
        root.innerHTML = `<style>
            :host { display: block; min-width: 0; }
            [hidden] { display: none !important; }
            .toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; padding: 4px 10px; }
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
            .empty { padding: 8px 10px; color: var(--cat-muted); }
        </style>
        <div class="toolbar"><cap-button data-filter></cap-button><slot name="tools"></slot></div>
        <slot name="status"></slot><div class="grid"></div><div class="empty" role="status" hidden></div>`;
        this.filter = root.querySelector('[data-filter]');
        this.grid = root.querySelector('.grid');
        this.empty = root.querySelector('.empty');
        this.filter.addEventListener('click', () => {
            this.favoritesOnly = !this.favoritesOnly;
            this.updateList();
            this.emit('preset-filter', this.favoritesOnly);
        });
    }

    setPresets(rows, {favoritesOnly, filterLabel, favoriteLabel, addLabel, emptyLabel}) {
        this.favoritesOnly = favoritesOnly;
        this.filter.innerHTML = iconHtml('star', 14);
        this.filter.append(document.createTextNode(filterLabel));
        this.empty.textContent = emptyLabel;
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
        for (const card of this.grid.children) {
            card.hidden = this.favoritesOnly && card.querySelector('[data-favorite]').getAttribute('aria-pressed') !== 'true';
        }
        this.empty.hidden = !this.favoritesOnly || !!this.grid.querySelector('.card:not([hidden])');
    }

    emit(type, detail) {
        this.dispatchEvent(new CustomEvent(type, {detail}));
    }
}

if (!customElements.get('cap-preset-library')) customElements.define('cap-preset-library', PresetLibrary);
