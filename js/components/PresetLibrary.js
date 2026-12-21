import './Button.js';
import {iconHtml} from '../cap_icons.js';

class PresetLibrary extends HTMLElement {
    constructor() {
        super();
        const root = this.attachShadow({mode: 'open'});
        root.innerHTML = `<style>
            :host { display: flex; flex: 1; flex-direction: column; min-width: 0; min-height: 0; }
            [hidden] { display: none !important; }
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
            :host(:is([data-category="filters"],[data-category="effects"])) .card { align-content: start; }
            :host(:is([data-category="filters"],[data-category="effects"])) .name { white-space: normal; overflow-wrap: anywhere; }
            .empty { padding: 8px 10px; color: var(--cat-muted); }
        </style>
        <div class="list"><div class="grid"></div><div class="empty" role="status" hidden></div></div>`;
        this.grid = root.querySelector('.grid');
        this.empty = root.querySelector('.empty');
    }

    setPresets(rows, {filters, favoriteLabel, addLabel, emptyLabel, noMatchesLabel}) {
        this.previewCard = null;
        this.emptyLabel = emptyLabel;
        this.noMatchesLabel = noMatchesLabel;
        this.grid.replaceChildren();
        for (const {id, name, thumbnail, favorite, group} of rows) {
            const card = document.createElement('div');
            card.className = 'card';
            card.title = name;
            if (group) card.dataset.group = group;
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
            });
            card.addEventListener('click', () => this.emit('preset-add', id));
            const preview = active => {
                if (active) this.previewCard = card;
                else if (this.previewCard === card) this.previewCard = null;
                this.emit('preset-preview', {id, active});
            };
            card.dataset.id = id;
            card.addEventListener('pointerenter', () => preview(true));
            card.addEventListener('pointerleave', () => preview(false));
            card.addEventListener('focusin', () => preview(true));
            card.addEventListener('focusout', event => {
                if (!card.contains(event.relatedTarget)) preview(false);
            });
            this.grid.append(card);
        }
        this.applyFilters(filters);
    }

    applyFilters({group = 'all', query = '', favoritesOnly = false} = {}) {
        const search = query.trim().toLowerCase();
        this.grid.parentElement.scrollTop = 0;
        for (const card of this.grid.children) {
            const hidden = (favoritesOnly && card.querySelector('[data-favorite]').getAttribute('aria-pressed') !== 'true')
                || (group !== 'all' && group !== card.dataset.group)
                || (search !== '' && !card.title.toLowerCase().includes(search));
            if (hidden && card === this.previewCard) {
                this.previewCard = null;
                this.emit('preset-preview', {id: card.dataset.id, active: false});
            }
            card.hidden = hidden;
        }
        this.empty.hidden = !!this.grid.querySelector('.card:not([hidden])');
        this.empty.textContent = favoritesOnly && !search ? this.emptyLabel : this.noMatchesLabel;
    }

    emit(type, detail) {
        this.dispatchEvent(new CustomEvent(type, {detail}));
    }
}

if (!customElements.get('cap-preset-library')) customElements.define('cap-preset-library', PresetLibrary);
