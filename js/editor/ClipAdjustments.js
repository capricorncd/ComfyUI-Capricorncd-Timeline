// The same 17-point RGB lattice and operations are used by the FFmpeg export.
export const HUE_BANDS = ['red', 'orange', 'yellow', 'green', 'cyan', 'blue', 'purple', 'magenta'];
const angles = [0, 30, 60, 120, 180, 240, 270, 310, 360];
const size = 17;
const clamp = n => Math.max(0, Math.min(1, n));
const value = (state, key) => Math.max(-100, Math.min(100, Number(state[key]) || 0)) / 100;
const cubes = new WeakMap();
const basic = ['temperature','tint','saturation','brightness','contrast','highlights','shadows','brilliance','sharpen','grain','fade','vignette'];
const keys = [...basic, ...HUE_BANDS.flatMap(band => ['hue','sat','light'].map(axis => band+'_'+axis))];

export function normalizeClipAdjustments(raw) {
    if (!raw || typeof raw !== 'object') return null;
    const result = raw.enabled === false ? {enabled:false} : {};
    for (const key of keys) {
        if (!Number.isFinite(raw[key])) continue;
        const min = ['sharpen','grain','fade'].includes(key) ? 0 : -100;
        const amount = Math.max(min, Math.min(100,raw[key]));
        if (amount) result[key] = amount;
    }
    return Object.keys(result).length ? result : null;
}

export function adjustmentCube(state) {
    if (cubes.has(state)) return cubes.get(state);
    const temperature = value(state, 'temperature') * 0.13, tint = value(state, 'tint') * 0.10;
    const brightness = value(state, 'brightness') * 0.32, contrast = 2 ** (value(state, 'contrast') * 1.5);
    const saturation = 1 + value(state, 'saturation'), fade = Math.max(0, value(state, 'fade'));
    const highlights = value(state, 'highlights'), shadows = value(state, 'shadows'), brilliance = value(state, 'brilliance');
    const bands = HUE_BANDS.map(band => ['hue', 'sat', 'light'].map(key => value(state, band + '_' + key)));
    const hasHsl = bands.some(band => band.some(Boolean));
    const colors = new Float32Array(size ** 3 * 3);
    let offset = 0;
    for (let b = 0; b < size; b++) for (let g = 0; g < size; g++) for (let r = 0; r < size; r++) {
        let R = r / (size - 1), G = g / (size - 1), B = b / (size - 1);
        if (hasHsl) {
            const hi = Math.max(R,G,B), lo = Math.min(R,G,B), chroma = hi - lo;
            if (chroma > 0) {
                let hue = ((hi === R ? (G-B)/chroma : hi === G ? 2+(B-R)/chroma : 4+(R-G)/chroma) * 60 + 360) % 360;
                const i = angles.findIndex((end,k) => k > 0 && hue < end) - 1;
                const f = (hue - angles[i]) / (angles[i+1] - angles[i]);
                const blend = k => bands[i][k] * (1-f) + bands[(i+1)%8][k] * f;
                let light = (hi+lo)/2;
                const sat = clamp(chroma / (1-Math.abs(2*light-1)) * (1+blend(1)));
                light = clamp(light + blend(2) * 0.35 * Math.min(1,chroma*4));
                hue = (hue + blend(0)*45 + 360) % 360;
                const c = (1-Math.abs(2*light-1))*sat;
                const channel = shift => light + c*(Math.max(0, Math.min(1, Math.abs(((hue/60+shift)%6)-3)-1))-0.5);
                R = channel(0); G = channel(4); B = channel(2);
            }
        }
        R += temperature+tint/2; G -= tint; B += -temperature+tint/2;
        const luma = R*0.2126 + G*0.7152 + B*0.0722, y = clamp(luma);
        const lift = brightness + highlights*0.36*y**3 + shadows*0.36*(1-y)**3 + brilliance*0.22*Math.sin(Math.PI*y);
        for (const channel of [R,G,B]) {
            const v = (luma + (channel-luma)*saturation - 0.5)*contrast + 0.5 + lift;
            colors[offset++] = clamp(v*(1-0.32*fade)+0.20*fade);
        }
    }
    const cube = {size, presets:{adjust:colors}};
    cubes.set(state,cube);
    return cube;
}

export function adjustmentEffects(state) {
    return [Math.max(0,value(state,'sharpen'))*0.5, Math.max(0,value(state,'grain'))*0.22, value(state,'vignette')*0.8];
}

// Match the shader when WebGL is unavailable. Alpha is kept throughout.
export function sharpenPixels(pixels, width, height, amount) {
    if (!amount) return;
    const src = pixels.slice();
    for (let y=0; y<height; y++) for (let x=0; x<width; x++) {
        const i=(y*width+x)*4;
        for (let c=0; c<3; c++) {
            const k=i+c;
            pixels[k]=src[k]+amount*(4*src[k]-src[x?k-4:k]-src[x+1<width?k+4:k]
                -src[y?k-width*4:k]-src[y+1<height?k+width*4:k]);
        }
    }
}

export function finishPixels(pixels,width,height,grain,vignette,frame) {
    if (!grain && !vignette) return;
    for (let y=0; y<height; y++) for (let x=0; x<width; x++) {
        const i=(y*width+x)*4, u=(x+0.5)/width-0.5, v=(y+0.5)/height-0.5;
        const seed=(x*37+y*17+(frame%251)*13)%251;
        const noise=((((seed+19)*(seed+71)+x%251)%251)/250-0.5)*grain*255;
        const gain=1-2*vignette*(u*u+v*v);
        for (let c=0;c<3;c++) pixels[i+c]=pixels[i+c]*gain+noise;
    }
}
