import './TabButton.js';
import './Slider.js';
import {makeT} from '../cap_i18n.js';
import {HUE_BANDS} from '../editor/ClipAdjustments.js';

export const adjustT = makeT({
    en: {
        adjust: 'Adjust', basic: 'Basic', color: 'Color', light: 'Light', effects: 'Effects',
        enable: 'Enable adjustments', reset: 'Reset', temperature: 'Temperature', tint: 'Tint', saturation: 'Saturation',
        brightness: 'Brightness', contrast: 'Contrast', highlights: 'Highlights', shadows: 'Shadows', brilliance: 'Brilliance',
        sharpen: 'Sharpen', grain: 'Grain', fade: 'Fade', vignette: 'Vignette', hue: 'Hue',
        lightness: 'Lightness', red: 'Red', orange: 'Orange', yellow: 'Yellow', green: 'Green',
        cyan: 'Cyan', blue: 'Blue', purple: 'Purple', magenta: 'Magenta',
    },
    zh: {
        adjust: '调节', basic: '基础', color: '色彩', light: '明度', effects: '效果',
        enable: '启用调节', reset: '重置', temperature: '色温', tint: '色调', saturation: '饱和度',
        brightness: '亮度', contrast: '对比度', highlights: '高光', shadows: '阴影', brilliance: '光感',
        sharpen: '锐化', grain: '颗粒', fade: '褪色', vignette: '暗角', hue: '色相',
        lightness: '亮度', red: '红', orange: '橙', yellow: '黄', green: '绿',
        cyan: '青', blue: '蓝', purple: '紫', magenta: '洋红',
    },
    ja: {
        adjust: '調整', basic: '基本', color: '色彩', light: '明るさ', effects: '効果',
        enable: '調整を有効にする', reset: 'リセット', temperature: '色温度', tint: '色かぶり', saturation: '彩度',
        brightness: '明るさ', contrast: 'コントラスト', highlights: 'ハイライト', shadows: 'シャドウ', brilliance: 'ブリリアンス',
        sharpen: 'シャープ', grain: '粒子', fade: 'フェード', vignette: '周辺光量', hue: '色相',
        lightness: '輝度', red: '赤', orange: 'オレンジ', yellow: '黄', green: '緑',
        cyan: 'シアン', blue: '青', purple: '紫', magenta: 'マゼンタ',
    },
});

const groups = {
    color: ['temperature','tint','saturation'],
    light: ['brightness','contrast','highlights','shadows','brilliance'],
    effects: ['sharpen','grain','fade','vignette'],
};
const swatches = ['#ed4a48','#ef923e','#ebd940','#4acb57','#43cdd2','#4593ec','#985be9','#df52c9'];

class ClipAdjustmentsPanel extends HTMLElement {
    constructor() {
        super();
        const root = this.attachShadow({mode:'open'});
        const row = (key, label = key) => {
            const min = ['sharpen','grain','fade'].includes(key) ? 0 : -100;
            return `<div class="row" data-key="${key}"><label for="slider-${key}">${adjustT(label)}</label>
                <cap-slider default-value="0" reset-label="${adjustT('reset')} · ${adjustT(label)}">
                    <input id="slider-${key}" type="range" min="${min}" max="100" step="1" value="0">
                </cap-slider><input type="number" min="${min}" max="100" step="1" aria-label="${adjustT(label)}" value="0"></div>`;
        };
        root.innerHTML = `<style>
            :host{display:block;min-height:0;overflow:auto;padding:8px 12px;color:var(--cat-text)}
            :host([hidden]),[hidden]{display:none!important}
            nav,.head,.bands{display:flex;align-items:center;gap:6px}
            nav{margin-bottom:12px} nav cap-tab-button{flex:1}
            .head{justify-content:space-between}.head label{display:flex;align-items:center;gap:6px}
            fieldset{padding:0;border:0;min-width:0;margin:10px 0}
            h4{font-size:inherit;font-weight:600;color:var(--cat-muted);margin:14px 0 6px}
            .row{display:grid;grid-template-columns:minmax(4em,auto) minmax(55px,1fr) 4em;align-items:center;gap:6px;margin:6px 0}
            .row input[type=number]{box-sizing:border-box;min-width:0;width:100%;background:var(--cat-raised);color:inherit;border:1px solid var(--cat-border);border-radius:4px;padding:3px}
            [data-key=temperature]{--rail:linear-gradient(90deg,#467bfa,#b0b5bb,#eac23a)}
            [data-key=tint]{--rail:linear-gradient(90deg,#399954,#aab0b6,#d34fbe)}
            [data-key=saturation]{--rail:linear-gradient(90deg,#73777b,#e04c4f)}
            [data-key=sat]{--rail:linear-gradient(90deg,#73777b,var(--band))}
            [data-key=lightness]{--rail:linear-gradient(90deg,#222,var(--band),#f6f6f6)}
            [data-key=hue]{--rail:linear-gradient(90deg,var(--band-low),var(--band),var(--band-high))}
            :is([data-key=temperature],[data-key=tint],[data-key=saturation],[data-pane=hsl] .row) input[type=range]{
                appearance:none;height:4px;border-radius:3px;background:var(--rail)}
            input[type=range]:disabled{opacity:.5}
            .bands{flex-wrap:wrap;margin:10px 0}.bands cap-button{flex:1}.swatch{display:block;width:14px;height:14px;border-radius:50%}
        </style>
        <nav role="tablist"><cap-tab-button variant="tab-button" size="small" data-page="basic">${adjustT('basic')}</cap-tab-button>
        <cap-tab-button variant="tab-button" size="small" data-page="hsl">HSL</cap-tab-button></nav>
        <div class="head"><label><input type="checkbox" data-enable>${adjustT('enable')}</label><cap-button data-reset size="small">${adjustT('reset')}</cap-button></div>
        <fieldset><section data-pane="basic">${Object.entries(groups).map(([title,keys])=>`<h4>${adjustT(title)}</h4>${keys.map(k=>row(k)).join('')}`).join('')}</section>
        <section data-pane="hsl"><div class="bands">${HUE_BANDS.map((band,i)=>`<cap-button size="small" shape="square" data-band="${band}" title="${adjustT(band)}" aria-label="${adjustT(band)}"><span class="swatch" style="background:${swatches[i]}"></span></cap-button>`).join('')}</div>
        ${row('hue')}${row('sat','saturation')}${row('lightness')}</section></fieldset>`;
        this.page = 'basic';
        this.band = 'red';
        this.state = {};
        root.addEventListener('click', e=>{
            const btn=e.target.closest('[data-page],[data-band],[data-reset]');
            if (!btn) return;
            if (btn.dataset.page) this.page=btn.dataset.page;
            if (btn.dataset.band) this.band=btn.dataset.band;
            if (btn.hasAttribute('data-reset') && !this.locked) {
                const keep = Object.fromEntries(Object.entries(this.state).filter(([key])=>
                    key==='enabled' || (this.page==='basic' ? key.includes('_') : !key.includes('_'))));
                this.edit(keep);
            }
            this.sync();
        });
        root.querySelector('nav').addEventListener('keydown', e=>{
            if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
            e.preventDefault(); e.stopPropagation();
            const tab=root.querySelector('[data-page="'+(this.page==='basic'?'hsl':'basic')+'"]');
            tab.click(); tab.focus();
        });
        root.addEventListener('input', e=>{
            if (this.locked) return;
            if (e.target.hasAttribute('data-enable')) {
                const next={...this.state};
                if (e.target.checked) delete next.enabled; else next.enabled=false;
                this.edit(next); this.sync(); return;
            }
            const row=e.target.closest('[data-key]');
            if (!row || !Number.isFinite(e.target.valueAsNumber)) return;
            const key=this.key(row), next={...this.state};
            const value=Math.max(Number(e.target.min),Math.min(100,Math.round(e.target.valueAsNumber)));
            if (value) next[key]=value; else delete next[key];
            this.edit(next,e.target);
            for (const input of row.querySelectorAll('input')) if (input!==e.target) input.value=value;
        });
        for (const type of ['change','focusout']) root.addEventListener(type,()=>{ this.editing=null; this.sync(); });
    }
    key(row) {
        const key=row.dataset.key;
        return row.closest('[data-pane="hsl"]') ? this.band+'_'+(key==='lightness'?'light':key) : key;
    }
    edit(next, input=null) {
        const begin=!input || input!==this.editing;
        this.editing=input;
        this.state=next;
        this.dispatchEvent(new CustomEvent('adjustmentchange',{detail:{state:next,begin,clipId:this.clipId}}));
    }
    showClip(clip, state) {
        if (this.clipId!==clip.id) this.editing=null;
        this.clipId=clip.id; this.locked=clip.track.locked; this.state=state || {};
        this.sync();
    }
    sync() {
        const root=this.shadowRoot;
        for (const tab of root.querySelectorAll('[data-page]')) {
            const selected=tab.dataset.page===this.page;
            tab.setAttribute('aria-selected',String(selected)); tab.tabIndex=selected?0:-1;
        }
        for (const pane of root.querySelectorAll('[data-pane]')) pane.hidden=pane.dataset.pane!==this.page;
        for (const band of root.querySelectorAll('[data-band]')) band.setAttribute('aria-pressed',String(band.dataset.band===this.band));
        const hue = [0,30,60,120,180,240,270,310][HUE_BANDS.indexOf(this.band)];
        const pane = root.querySelector('[data-pane=hsl]');
        pane.style.setProperty('--band',swatches[HUE_BANDS.indexOf(this.band)]);
        pane.style.setProperty('--band-low',`hsl(${hue-45} 72% 55%)`);
        pane.style.setProperty('--band-high',`hsl(${hue+45} 72% 55%)`);
        const disabled=!!this.locked || this.state.enabled===false;
        root.querySelector('[data-enable]').checked=this.state.enabled!==false;
        root.querySelector('[data-enable]').disabled=!!this.locked;
        const reset = root.querySelector('[data-reset]');
        reset.title = adjustT('reset') + ' · ' + (this.page==='hsl'?'HSL':adjustT('basic'));
        reset.disabled = !!this.locked || !Object.keys(this.state).some(key=>key!=='enabled' && (key.includes('_') === (this.page==='hsl')));
        for (const row of root.querySelectorAll('[data-key]')) for (const input of row.querySelectorAll('input')) {
            input.disabled=disabled;
            if (input!==this.editing) input.value=this.state[this.key(row)] || 0;
        }
    }
}
customElements.define('cap-clip-adjustments',ClipAdjustmentsPanel);
