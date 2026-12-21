export const EFFECT_GROUPS = {
    bloom: ['fx-bloom', 'fx-silk', 'fx-flare', 'fx-streak'],
    glitch: ['fx-rgb', 'fx-tear', 'fx-blocks', 'fx-vhs'],
    retro: ['fx-grain', 'fx-scratches', 'fx-leak', 'fx-sepia'],
    mv: ['fx-flash', 'fx-dip', 'fx-zoom-echo', 'fx-double'],
    light: ['fx-sunset', 'fx-neon', 'fx-mist', 'fx-vignette'],
    air: ['fx-snow', 'fx-rain', 'fx-petals', 'fx-bokeh'],
    lens: ['fx-focus-in', 'fx-focus-out', 'fx-push', 'fx-pull', 'fx-breath', 'fx-beat'],
    aperture: ['fx-bokeh-heart', 'fx-bokeh-star', 'fx-bokeh-hex', 'fx-bokeh-round'],
    motion: ['fx-shake', 'fx-sway', 'fx-rise', 'fx-orbit'],
    style: ['fx-mono', 'fx-negative', 'fx-mosaic', 'fx-scan'],
    split: ['fx-mirror-x', 'fx-mirror-y', 'fx-mirror-xy', 'fx-quad'],
    frame: ['fx-cinema', 'fx-matte', 'fx-finder', 'fx-film'],
};

export const VIDEO_EFFECTS = Object.values(EFFECT_GROUPS).flat();
export const isVideoEffect = id => VIDEO_EFFECTS.includes(id);
const animatedEffects = new Set([
    ...EFFECT_GROUPS.lens, ...EFFECT_GROUPS.motion, ...EFFECT_GROUPS.air,
    'fx-flare', 'fx-streak', 'fx-leak', 'fx-tear', 'fx-blocks', 'fx-vhs',
    'fx-grain', 'fx-scratches', 'fx-flash', 'fx-dip', 'fx-zoom-echo',
]);

// Camera positions are fractions of the source frame. Keep the same local
// clock and crop bounds in backend/video_effects.py, including after a seek.
function camera(ctx, id, strength, time, progress) {
    let zoom = .095, x = 0, y = 0;
    switch (id) {
        case 'fx-push': zoom = .17 * progress; break;
        case 'fx-pull': zoom = .17 * (1 - progress); break;
        case 'fx-breath': zoom = .055 * (1 - Math.cos(time * 2.5)); break;
        case 'fx-beat': zoom = .14 * (.5 + .5 * Math.cos(time * Math.PI * 4)) ** 4; break;
        case 'fx-zoom-echo': zoom = .105 + .065 * Math.sin(time * 4); break;
        case 'fx-shake':
            zoom = .028;
            x = .65 * Math.sin(time * 24) + .35 * Math.cos(time * 41);
            y = .7 * Math.cos(time * 31) + .3 * Math.sin(time * 47);
            break;
        case 'fx-sway': x = Math.sin(time * 2); break;
        case 'fx-rise': y = 1 - 2 * progress; break;
        case 'fx-orbit': x = Math.cos(time * 3); y = Math.sin(time * 3); break;
    }
    const {width: w, height: h} = ctx.canvas;
    const inset = strength * zoom, size = 1 - 2 * inset;
    ctx.drawImage(ctx.canvas, w * inset * (1 + x), h * inset * (1 + y), w * size, h * size, 0, 0, w, h);
}

// Extend the edge pixels before blurring. Transparent padding would leave a
// sharp border when the blurred picture is drawn over the original frame.
function blurFrame(ctx, padded, radius) {
    const {width: w, height: h} = ctx.canvas;
    const pad = (padded.canvas.width - w) / 2;
    for (const [x, sw, dx, dw] of [[0, 1, 0, pad], [0, w, pad, w], [w - 1, 1, w + pad, pad]]) {
        for (const [y, sh, dy, dh] of [[0, 1, 0, pad], [0, h, pad, h], [h - 1, 1, h + pad, pad]]) {
            padded.drawImage(ctx.canvas, x, y, sw, sh, dx, dy, dw, dh);
        }
    }
    ctx.filter = `blur(${radius}px)`;
    ctx.drawImage(padded.canvas, -pad, -pad);
    ctx.filter = 'none';
}

// The same aperture is used as a dilation mask in backend/video_effects.py.
function inAperture(id, x, y) {
    if (id === 'fx-bokeh-heart') {
        const u = x * 1.15, v = .12 - y * 1.14;
        return (u*u + v*v - 1) ** 3 <= u*u * v**3;
    }
    if (id === 'fx-bokeh-star') {
        const a = Math.PI / 5;
        const t = Math.abs(Math.abs(Math.atan2(x, -y)) % (2*a) - a);
        return Math.hypot(x, y) * (Math.cos(a-t) + 2.4 * Math.sin(a-t)) <= 1;
    }
    if (id === 'fx-bokeh-hex') return Math.abs(y) <= .866 && Math.abs(x) + Math.abs(y) / Math.sqrt(3) <= 1;
    return x*x + y*y <= 1;
}

function lightBuffer(width, height) {
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    // Keep both light maps in software to avoid a GPU round trip for the mean.
    return canvas.getContext('2d', {willReadFrequently: true});
}

// Spread only local highlights, so the shapes follow the actual picture and
// a uniformly lit wall stays flat. Read back only the small light map.
function bokeh(ctx, map, padded, preset, strength) {
    const {width: w, height: h} = map.canvas;
    map.imageSmoothingQuality = 'high';
    map.drawImage(ctx.canvas, 0, 0, w, h);
    const source = map.getImageData(0, 0, w, h).data;
    blurFrame(map, padded, 5);
    const mean = map.getImageData(0, 0, w, h).data;
    const radius = 12;
    const lights = map.createImageData(w + 2 * radius, h + 2 * radius);
    const pixels = lights.data, offsets = [];
    for (let y = -radius; y <= radius; y++) for (let x = -radius; x <= radius; x++) {
        if (inAperture(preset, x / radius, y / radius)) offsets.push(4 * (y * lights.width + x));
    }
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const i = 4 * (y * w + x);
        const base = 4 * ((y + radius) * lights.width + x + radius);
        for (let c = 0; c < 3; c++) {
            const light = (source[i+c] - .65 * mean[i+c] - 112) * 2.1;
            if (light <= 0) continue;
            for (const offset of offsets) {
                const p = base + offset;
                pixels[p+c] = Math.max(pixels[p+c], light);
                pixels[p+3] = 255;
            }
        }
    }
    map.putImageData(lights, -radius, -radius);
    ctx.globalCompositeOperation = 'screen';
    ctx.globalAlpha = strength;
    ctx.filter = `blur(${.65 * ctx.canvas.width / w}px)`;
    ctx.drawImage(map.canvas, 0, 0, ctx.canvas.width, ctx.canvas.height);
}

function particles(ctx, id, time, w, h) {
    const [count, speed, color] = {
        'fx-snow': [112, .16, '#f4faff'],
        'fx-rain': [152, .92, '#cce4ff'],
        'fx-petals': [56, .12, '#ffb8d2'],
        'fx-bokeh': [38, -.07, '#ffda82'],
    }[id];
    const side = Math.min(w, h);
    const alpha = ctx.globalAlpha * (id === 'fx-bokeh' ? .46 : 1);
    ctx.fillStyle = ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1, side * .0014);
    // A repeatable tile avoids random jumps when scrubbing or exporting.
    for (let i = 1; i <= count; i++) {
        const x = (i * .618034 % 1) * w;
        const y = ((i * .414214 + time * speed) % 1 + 1) % 1 * h;
        const size = .4 + i * .732051 % 1;
        ctx.globalAlpha = alpha * (.4 + i * .236068 % .6);
        const r = size * side * (id === 'fx-bokeh' ? .053 : id === 'fx-petals' ? .013 : .005);
        for (const cy of [y, y < h / 2 ? y + h : y - h]) {
            if (cy < -r - .06 * side || cy > h + r) continue;
            ctx.beginPath();
            if (id === 'fx-rain') {
                ctx.moveTo(x, cy);
                ctx.lineTo(x - size * side * .009, cy + size * side * .036);
                ctx.stroke();
            } else {
                const petal = id === 'fx-petals';
                if (id === 'fx-bokeh') {
                    const light = ctx.createRadialGradient(x, cy, r * .85, x, cy, r * 1.1);
                    light.addColorStop(0, color);
                    light.addColorStop(1, color + '00');
                    ctx.fillStyle = light;
                }
                ctx.ellipse(x, cy, r, petal ? r * .46 : r, petal ? i * 2 : 0, 0, Math.PI * 2);
                ctx.fill();
            }
        }
    }
}

function lighting(ctx, id, w, h) {
    const glow = (x, y, radius, color, edge = false) => {
        const r = Math.hypot(w, h) * radius;
        const gradient = ctx.createRadialGradient(x * w, y * h, 0, x * w, y * h, r);
        gradient.addColorStop(edge ? .36 : 0, edge ? color + '00' : color);
        gradient.addColorStop(1, edge ? color : color + '00');
        ctx.fillStyle = gradient;
        ctx.fillRect(0, 0, w, h);
    };
    if (id === 'fx-sunset') glow(.06, .04, .66, '#ff963d');
    if (id === 'fx-mist') glow(.56, 1.15, .75, '#effaff');
    if (id === 'fx-vignette') glow(.5, .5, .5, '#000000', true);
    if (id === 'fx-neon') {
        glow(0, .35, .45, '#ff2397');
        glow(1, .65, .45, '#00d5ff');
    }
}

function movingLight(ctx, id, t, w, h) {
    const strength = ctx.globalAlpha;
    const spot = (x, y, rx, ry, color, alpha) => {
        ctx.save();
        ctx.translate(x * w, y * h);
        ctx.scale(rx * w, ry * h);
        const light = ctx.createRadialGradient(0, 0, 0, 0, 0, 1);
        light.addColorStop(0, color);
        light.addColorStop(1, color + '00');
        ctx.fillStyle = light;
        ctx.globalAlpha = strength * alpha;
        ctx.fillRect(-1, -1, 2, 2);
        ctx.restore();
    };
    if (id === 'fx-streak') {
        ctx.translate(0, h * .18 * Math.sin(t * 1.8));
        spot(.45, .46, .74, .13, '#246aff', .65);
        spot(.45, .46, .68, .014, '#9cdfff', .95);
        spot(.45, .46, .09, .085, '#eefaff', 1);
    } else if (id === 'fx-flare') {
        ctx.translate(w * .13 * Math.sin(t * 1.5), 0);
        spot(.29, .22, .28, .36, '#ffad52', .8);
        spot(.29, .22, .095, .13, '#fffde7', 1);
        spot(.29, .22, .29, .013, '#fff7c9', .9);
        spot(.52, .54, .04, .06, '#fffaa4', .52);
        spot(.69, .78, .11, .15, '#6df5ed', .44);
    } else {
        ctx.translate(w * (-.27 + .22 * Math.sin(t * 2.3)), 0);
        spot(.12, .7, .5, 1.3, '#ff3415', .94);
        spot(.13, .84, .26, 1.2, '#ffae27', .92);
        spot(.15, .92, .1, .8, '#fff6bb', .97);
    }
}

// Isolate one channel at a time without reading the full frame back to the CPU.
function rgbShift(ctx, tmp, w, h, shift) {
    for (const [color, mask, dx] of [['#f00', '#0ff', shift], ['#00f', '#ff0', -shift]]) {
        tmp.globalCompositeOperation = 'copy';
        tmp.drawImage(ctx.canvas, 0, 0);
        tmp.globalCompositeOperation = 'multiply';
        tmp.fillStyle = color;
        tmp.fillRect(0, 0, w, h);
        ctx.globalCompositeOperation = 'multiply';
        ctx.fillStyle = mask;
        ctx.fillRect(0, 0, w, h);
        ctx.globalCompositeOperation = 'lighter';
        ctx.drawImage(tmp.canvas, dx, 0);
        ctx.drawImage(tmp.canvas, dx > 0 ? 0 : w - 1, 0, 1, h, dx > 0 ? 0 : w - shift, 0, shift, h);
    }
    tmp.globalCompositeOperation = ctx.globalCompositeOperation = 'source-over';
}

function displace(ctx, id, strength, time, w, h) {
    const strips = id === 'fx-tear';
    const step = Math.floor(time * 8 + .0001);
    const shift = Math.max(1, Math.round(w * .087 * strength));
    const bw = strips ? w - shift : Math.round(w * .23);
    for (let i = 0; i < (strips ? 2 : 5); i++) {
        const bh = Math.max(1, Math.round(h * (i % 2 ? .044 : .092)));
        const dx = i % 2 ? -shift : shift;
        const x = strips ? 0 : Math.floor((w - bw - shift) * ((i * 37 + step * 23) % 97) / 97);
        const phase = strips ? .5 + .48 * Math.sin(time * 7 + i * 3) : ((i * 29 + step * 41) % 101) / 101;
        const y = Math.floor((h - bh) * phase);
        ctx.drawImage(ctx.canvas, x + Math.max(0, -dx), y, bw, bh, x + Math.max(0, dx), y, bw, bh);
    }
}

// The renderer reuses one tile. Its phase depends on clip time, never on the
// number of frames drawn, so seeking back to a frame restores the same grain.
function grainTile() {
    const tile = document.createElement('canvas');
    tile.width = tile.height = 128;
    const ctx = tile.getContext('2d');
    const pixels = ctx.createImageData(128, 128);
    let seed = 17;
    for (let i = 0; i < pixels.data.length; i += 4) {
        seed = (Math.imul(1664525, seed) + 1013904223) >>> 0;
        pixels.data[i] = pixels.data[i + 1] = pixels.data[i + 2] = seed >>> 24;
        pixels.data[i + 3] = 255;
    }
    ctx.putImageData(pixels, 0, 0);
    return tile;
}

function filmMarks(ctx, id, time, w, h) {
    const vhs = id === 'fx-vhs';
    const phase = (time * (vhs ? .36 : .67)) % 1;
    const alpha = ctx.globalAlpha;
    ctx.fillStyle = '#fff';
    for (let i = 1; i <= (vhs ? 40 : 90); i++) {
        const x = (i * .618034 % 1) * w;
        const y = (phase + (i * .414214 % 1) * (vhs ? .09 : 1)) % 1 * h;
        ctx.globalAlpha = alpha * (.2 + (i * .73 % .5));
        const width = vhs ? w * (.06 + i * .13 % .4) : Math.max(1, w * .0014);
        const height = Math.max(1, h * (vhs ? .002 : i % 8 ? .003 : .2));
        ctx.fillRect(Math.floor(x), Math.floor(y), Math.round(width), Math.round(height));
        if (y + height > h) ctx.fillRect(Math.floor(x), Math.floor(y) - h, Math.round(width), Math.round(height));
    }
}

function frame(ctx, id, w, h) {
    const side = Math.min(w, h);
    ctx.fillStyle = '#fff';
    if (id === 'fx-finder') {
        const pad = .06 * side, arm = .13 * side, line = Math.max(1, .006 * side);
        for (const dx of [-1, 1]) for (const dy of [-1, 1]) {
            const x = dx > 0 ? pad : w - pad, y = dy > 0 ? pad : h - pad;
            ctx.fillRect(x, y, dx * arm, dy * line);
            ctx.fillRect(x, y + dy * line, dx * line, dy * (arm - line));
        }
        ctx.fillStyle = '#ff4545';
        ctx.beginPath();
        ctx.arc(w - 2 * pad, 2 * pad, .019 * side, 0, Math.PI * 2);
        ctx.fill();
    } else if (id === 'fx-matte') {
        const line = .045 * side;
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = line;
        ctx.strokeRect(line / 2, line / 2, w - line, h - line);
    } else {
        const film = id === 'fx-film', bar = Math.max(1, Math.round(film ? .085 * side : .115 * h));
        ctx.fillStyle = '#000';
        ctx.fillRect(0, 0, w, bar);
        ctx.fillRect(0, h - bar, w, bar);
        if (film) {
            ctx.fillStyle = '#fff';
            for (let x = .25 * bar; x < w; x += 1.25 * bar) {
                ctx.fillRect(x, .27 * bar, .72 * bar, .46 * bar);
                ctx.fillRect(x, h - .73 * bar, .72 * bar, .46 * bar);
            }
        }
    }
}

function split(ctx, id, w, h, buffer) {
    const tile = id === 'fx-quad';
    const cols = id === 'fx-mirror-y' ? 1 : 2, rows = id === 'fx-mirror-x' ? 1 : 2;
    const tw = w / cols, th = h / rows;
    const source = buffer(Math.ceil(tw), Math.ceil(th));
    source.drawImage(ctx.canvas, 0, 0, tile ? w : tw, tile ? h : th, 0, 0, tw, th);
    for (let x = 0; x < cols; x++) for (let y = 0; y < rows; y++) {
        if (!tile && !x && !y) continue;
        ctx.save();
        ctx.translate(x * tw * (tile ? 1 : 2), y * th * (tile ? 1 : 2));
        ctx.scale(!tile && x ? -1 : 1, !tile && y ? -1 : 1);
        ctx.drawImage(source.canvas, 0, 0);
        ctx.restore();
    }
}

export class VideoEffectRenderer {
    _buffer(w, h) {
        const canvas = this.buffer ??= document.createElement('canvas');
        if (canvas.width !== w) canvas.width = w;
        if (canvas.height !== h) canvas.height = h;
        return canvas.getContext('2d');
    }

    apply(ctx, {preset, strength, elapsed = 0, duration = 1}, fps = 24) {
        if (!strength) return;
        const {width: w, height: h} = ctx.canvas;
        ctx.save();
        if (preset === 'fx-focus-in' || preset === 'fx-focus-out') {
            // Reach full focus on the last visible frame, before the clip ends.
            const last = Math.round(duration * fps) - 1;
            const at = Math.min(last, Math.floor(elapsed * fps + 1e-6));
            const t = last > 0 ? (preset === 'fx-focus-in' ? last - at : at) / last : 1;
            const maxBlur = Math.min(w, h) * .03 * strength;
            const pad = Math.ceil(maxBlur * 3);
            if (t > 0) blurFrame(ctx, this._buffer(w + 2*pad, h + 2*pad), maxBlur * (.5 - .5 * Math.cos(Math.PI * t)));
        } else if (EFFECT_GROUPS.aperture.includes(preset)) {
            const scale = 192 / Math.min(w, h);
            const mw = Math.round(w * scale), mh = Math.round(h * scale);
            if (this.lightMap?.canvas.width !== mw || this.lightMap.canvas.height !== mh) {
                this.lightMap = lightBuffer(mw, mh);
                this.lightPad = lightBuffer(mw + 32, mh + 32);
            }
            bokeh(ctx, this.lightMap, this.lightPad, preset, strength);
        } else if (preset === 'fx-bloom' || preset === 'fx-silk') {
            const tmp = this._buffer(w, h);
            const radius = Math.max(1, Math.min(w, h) * .022);
            tmp.clearRect(0, 0, w, h);
            tmp.filter = `blur(${radius}px)`;
            tmp.drawImage(ctx.canvas, 0, 0);
            tmp.filter = 'none';
            ctx.globalCompositeOperation = preset === 'fx-bloom' ? 'screen' : 'multiply';
            ctx.globalAlpha = .82 * strength;
            ctx.drawImage(tmp.canvas, 0, 0);
        } else if (preset === 'fx-rgb' || preset === 'fx-vhs') {
            const shift = Math.min(255, Math.max(1, Math.round(w * (preset === 'fx-vhs' ? .008 : .024) * strength)));
            rgbShift(ctx, this._buffer(w, h), w, h, shift);
            if (preset === 'fx-vhs') {
                ctx.globalAlpha = strength;
                filmMarks(ctx, preset, elapsed, w, h);
            }
        } else if (preset === 'fx-tear' || preset === 'fx-blocks') {
            displace(ctx, preset, strength, elapsed, w, h);
        } else if (EFFECT_GROUPS.lens.includes(preset) || EFFECT_GROUPS.motion.includes(preset)) {
            camera(ctx, preset, strength, elapsed, Math.min(1, elapsed / duration));
        } else if (preset === 'fx-mosaic') {
            // Round the grid dimensions, not the cell size. This covers the
            // final row and preserves the grid at different preview resolutions.
            const block = Math.max(1, .064 * Math.min(w, h) * strength);
            const bw = Math.round(w / block), bh = Math.round(h / block);
            // Halving in stages approximates area averaging on GPU canvases.
            let scale = block >= 4 ? 4 : block >= 2 ? 2 : 1;
            const small = this._buffer(bw * scale, bh * scale);
            small.drawImage(ctx.canvas, 0, 0, bw * scale, bh * scale);
            while (scale > 1) {
                const sw = bw * scale, sh = bh * scale;
                small.drawImage(small.canvas, 0, 0, sw, sh, 0, 0, sw / 2, sh / 2);
                scale /= 2;
            }
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(small.canvas, 0, 0, bw, bh, 0, 0, w, h);
        } else {
            ctx.globalAlpha = strength;
            if (preset === 'fx-flare' || preset === 'fx-streak' || preset === 'fx-leak') movingLight(ctx, preset, elapsed, w, h);
            if (preset === 'fx-scratches') filmMarks(ctx, preset, elapsed, w, h);
            if (preset === 'fx-grain') {
                const step = Math.floor(elapsed * 12 + .0001);
                const x = step * 46 % 128, y = step * 74 % 128;
                ctx.globalAlpha *= .25;
                ctx.fillStyle = ctx.createPattern(this.grain ??= grainTile(), 'repeat');
                ctx.translate(-x, -y);
                ctx.fillRect(x, y, w, h);
            }
            if (preset === 'fx-sepia') {
                ctx.filter = 'sepia(1)';
                ctx.drawImage(ctx.canvas, 0, 0);
            }
            if (preset === 'fx-flash' || preset === 'fx-dip') {
                // Put the peak on a real frame, even for one-frame and odd-length clips.
                const count = Math.max(1, Math.round(duration * fps));
                const peak = Math.floor(count / 2);
                const at = Math.min(count - 1, Math.floor(elapsed * fps + 1e-6));
                ctx.globalAlpha *= at < peak ? at / peak : (count - at) / (count - peak);
                ctx.fillStyle = preset === 'fx-flash' ? '#fff' : '#000';
                ctx.fillRect(0, 0, w, h);
            }
            if (preset === 'fx-zoom-echo') {
                ctx.globalAlpha *= .55;
                camera(ctx, preset, 1, elapsed);
            }
            if (preset === 'fx-double') {
                ctx.globalAlpha *= .5;
                ctx.translate(w, 0);
                ctx.scale(-1, 1);
                ctx.drawImage(ctx.canvas, 0, 0);
            }
            if (EFFECT_GROUPS.air.includes(preset)) particles(ctx, preset, elapsed, w, h);
            if (EFFECT_GROUPS.light.includes(preset)) lighting(ctx, preset, w, h);
            if (EFFECT_GROUPS.frame.includes(preset)) frame(ctx, preset, w, h);
            if (EFFECT_GROUPS.split.includes(preset)) split(ctx, preset, w, h, (w, h) => this._buffer(w, h));
            if (preset === 'fx-scan') {
                const step = Math.max(3, Math.round(h / 100));
                ctx.fillStyle = '#000';
                for (let y = 0; y < h; y += step) ctx.fillRect(0, y, w, Math.max(1, Math.round(step / 4)));
            }
            if (preset === 'fx-mono' || preset === 'fx-negative') {
                ctx.globalCompositeOperation = preset === 'fx-mono' ? 'saturation' : 'difference';
                ctx.fillStyle = '#fff';
                ctx.fillRect(0, 0, w, h);
            }
        }
        ctx.restore();
    }
}

export function effectThumbnails() {
    const sample = new Image();
    sample.src = new URL('../filters/sample.webp', import.meta.url);
    const ready = sample.decode();
    const renderer = new VideoEffectRenderer();
    return new Map(VIDEO_EFFECTS.map(preset => {
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 192;
        const ctx = canvas.getContext('2d');
        const paint = elapsed => {
            if (!sample.naturalWidth) return;
            ctx.drawImage(sample, 0, 0, 192, 192);
            // A dim scene with point lights makes the aperture visible at card size.
            if (EFFECT_GROUPS.aperture.includes(preset)) {
                ctx.fillStyle = '#081027c9';
                ctx.fillRect(0, 0, 192, 192);
                for (const [x, y, color] of [[28, 58, '#ffce84'], [73, 39, '#ff8ab8'], [143, 53, '#fff5c8'],
                    [164, 114, '#ffb468'], [80, 105, '#ffeab8'], [34, 150, '#86dfff'], [119, 148, '#ef9cff']]) {
                    ctx.fillStyle = color;
                    ctx.fillRect(x - 1, y - 1, 3, 3);
                }
            }
            renderer.apply(ctx, {preset, strength: .9, elapsed, duration: 3});
        };
        ready.then(() => paint(1));
        return [preset, {thumbnail: canvas, paint: animatedEffects.has(preset) ? paint : null}];
    }));
}
