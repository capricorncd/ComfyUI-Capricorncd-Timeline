import {adjustmentCube, adjustmentEffects, sharpenPixels, finishPixels} from './ClipAdjustments.js';
import {isVideoEffect} from './VideoEffects.js';

export const FILTER_PRESETS = ['fair', 'bright', 'natural', 'blur', 'sharpen'];
const standaloneSharpen = {sharpen: 1.5};
export const isLocalPreset = preset => /^local-[0-9]{1,24}-[a-f0-9]{32}$/.test(preset);
export const normalizePreset = preset => typeof preset === 'string'
    ? preset.replace(/^[a-z]{2}-(\d{1,24}-[a-f0-9]{32})$/, 'local-$1') : preset;

export function filterAssetURL(preset, extension) {
    const directory = isLocalPreset(preset) ? 'local/' : '';
    if (!directory && !FILTER_PRESETS.includes(preset)) throw new Error('Unknown filter');
    return new URL(`../filters/${directory}${preset}.${extension}`, import.meta.url);
}

export function activePortraitFilters(tracks, meta, time) {
    return [...tracks].reverse().flatMap(track => {
        if (track.type !== 'filter' || !track.visible) return [];
        return track.clips.filter(clip => time >= clip.startTime && time < clip.endTime).flatMap(clip => {
            const m = meta.get(clip.id);
            if (!m || m.disabled || m.visible === false || !(m.filterStrength > 0)) return [];
            const layer = {preset: m.filterPreset, strength: m.filterStrength};
            if (isVideoEffect(m.filterPreset)) {
                layer.elapsed = time - clip.startTime;
                layer.duration = clip.duration;
            }
            return [layer];
        });
    });
}

function sharpenWeights(profile, width, height, strength) {
    if (!profile?.sharpen) return [0, 0];
    const side = Math.max(width, height);
    const step = profile.reference_side ? Math.min(1, (side > 1000 ? 1000 / 1.1 : side) / profile.reference_side) : 1;
    const weight = Math.exp(-1 / 224);
    const tap = step * weight / (1 + 2 * weight), gain = profile.sharpen * strength;
    return [gain*tap*(1-2*tap), gain*tap*tap];
}

// Sliding sums keep the software blur linear in pixel count for any radius.
function boxBlurPass(source, target, width, height, radius, vertical) {
    const length = vertical ? height : width, lines = vertical ? width : height;
    const step = vertical ? width*4 : 4, lineStep = vertical ? 4 : width*4;
    const samples = radius*2+1;
    for (let line=0; line<lines; line++) {
        for (let channel=0; channel<3; channel++) {
            const base = line*lineStep+channel;
            let sum = source[base]*(radius+1);
            for (let j=1; j<=radius; j++) sum += source[base+Math.min(j,length-1)*step];
            for (let i=0; i<length; i++) {
                target[base+i*step] = sum/samples;
                sum += source[base+Math.min(length-1,i+radius+1)*step] - source[base+Math.max(0,i-radius)*step];
            }
        }
    }
}

function sharpenPortrait(pixels, width, height, edge, corner) {
    const source = pixels.slice();
    for (let y=0; y<height; y++) {
        const up = Math.max(0,y-1)*width*4, down = Math.min(height-1,y+1)*width*4;
        for (let x=0; x<width; x++) {
            const left = Math.max(0,x-1)*4, right = Math.min(width-1,x+1)*4;
            for (let c=0; c<3; c++) {
                const mid = x*4+c, row = y*width*4, value = source[row+mid];
                pixels[row+mid] = value
                    + edge*(4*value-source[row+left+c]-source[row+right+c]-source[up+mid]-source[down+mid])
                    + corner*(4*value-source[up+left+c]-source[up+right+c]-source[down+left+c]-source[down+right+c]);
            }
        }
    }
}

// The same sampled RGB cube is consumed by FFmpeg's trilinear LUT filter.
export class PortraitFilterRenderer {
    constructor(refresh) {
        this.refresh = refresh;
        this.imported = new Map();
        this.ready = fetch(new URL('../filters/portrait.json', import.meta.url)).then(response => {
            if (!response.ok) throw new Error('Portrait filters could not be loaded');
            return response.json();
        }).then(data => { this.data = data; this.refresh?.(); });
        this.ready.catch(error => console.error('[CapTE] portrait filters', error));
    }

    _lut(preset) {
        if (!isLocalPreset(preset)) return this.data;
        if (!this.imported.has(preset)) {
            const entry = {};
            this.imported.set(preset, entry);
            fetch(filterAssetURL(preset, 'rgb')).then(async response => {
                if (!response.ok) throw new Error(`Missing local filter: ${preset}`);
                const colors = new Float32Array(await response.arrayBuffer());
                const size = Math.round(Math.cbrt(colors.length / 3));
                if (size < 2 || size > 65 || size ** 3 * 3 !== colors.length) throw new Error('Invalid local LUT');
                if (this.imported.get(preset) !== entry) return;
                entry.data = {size, presets: {[preset]: colors}};
                this.refresh?.();
            }).catch(error => console.error('[CapTE] local filter', error));
        }
        return this.imported.get(preset).data;
    }

    _init() {
        this.canvas = document.createElement('canvas');
        const gl = this.gl = this.canvas.getContext('webgl2', {premultipliedAlpha: false, preserveDrawingBuffer: true});
        if (!gl) return;
        this.maxTextureSize = gl.getParameter(gl.MAX_TEXTURE_SIZE);
        const shader = (type, source) => {
            const s = gl.createShader(type); gl.shaderSource(s, source); gl.compileShader(s);
            if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
            return s;
        };
        const vertex = shader(gl.VERTEX_SHADER, `#version 300 es
            in vec2 position; out vec2 uv;
            void main(){ uv=(position+1.0)*0.5; gl_Position=vec4(position,0,1); }`);
        const fragment = shader(gl.FRAGMENT_SHADER, `#version 300 es
            precision highp float;
            uniform sampler2D frame; uniform highp sampler3D lut;
            uniform float strength; uniform float size; uniform vec4 effects; uniform vec2 unsharp;
            uniform ivec2 blur;
            in vec2 uv; out vec4 result;
            void main(){
                vec2 at=vec2(uv.x,1.0-uv.y);
                vec4 c=texture(frame,at);
                int radius=max(blur.x,blur.y);
                if(radius>0){
                    vec2 stepUV=vec2(sign(blur))/vec2(textureSize(frame,0));
                    vec3 sum=c.rgb;
                    for(int i=1;i<=radius;i++){
                        vec2 offset=float(i)*stepUV;
                        sum+=texture(frame,at-offset).rgb+texture(frame,at+offset).rgb;
                    }
                    result=vec4(sum/float(2*radius+1),c.a);
                    return;
                }
                if(effects.x>0.0 || unsharp.x>0.0){
                    vec2 stepUV=1.0/vec2(textureSize(frame,0));
                    vec2 dx=vec2(stepUV.x,0), dy=vec2(0,stepUV.y);
                    vec3 detail=(effects.x+unsharp.x)*(4.0*c.rgb-texture(frame,at+dx).rgb-texture(frame,at-dx).rgb
                        -texture(frame,at+dy).rgb-texture(frame,at-dy).rgb);
                    if(unsharp.y>0.0) detail+=unsharp.y*(4.0*c.rgb-texture(frame,at+dx+dy).rgb
                        -texture(frame,at+dx-dy).rgb-texture(frame,at-dx+dy).rgb-texture(frame,at-dx-dy).rgb);
                    c.rgb=clamp(c.rgb+detail,0.0,1.0);
                }
                if(size==0.0){result=c;return;}
                vec3 p=clamp(c.rgb,0.0,1.0)*(size-1.0);
                ivec3 a=ivec3(floor(p)), b=min(a+1,ivec3(int(size)-1)); vec3 f=fract(p);
                vec3 lo=mix(mix(texelFetch(lut,a,0).rgb,texelFetch(lut,ivec3(b.x,a.y,a.z),0).rgb,f.x),
                    mix(texelFetch(lut,ivec3(a.x,b.y,a.z),0).rgb,texelFetch(lut,ivec3(b.x,b.y,a.z),0).rgb,f.x),f.y);
                vec3 hi=mix(mix(texelFetch(lut,ivec3(a.x,a.y,b.z),0).rgb,texelFetch(lut,ivec3(b.x,a.y,b.z),0).rgb,f.x),
                    mix(texelFetch(lut,ivec3(a.x,b.y,b.z),0).rgb,texelFetch(lut,b,0).rgb,f.x),f.y);
                result=vec4(mix(c.rgb,mix(lo,hi,f.z),strength),c.a);
                if(effects.z!=0.0) result.rgb*=1.0-2.0*effects.z*dot(at-0.5,at-0.5);
                if(effects.y>0.0){
                    vec2 xy=floor(at*vec2(textureSize(frame,0)));
                    float seed=mod(xy.x*37.0+xy.y*17.0+13.0*effects.w,251.0);
                    result.rgb+=(mod((seed+19.0)*(seed+71.0)+mod(xy.x,251.0),251.0)/250.0-0.5)*effects.y;
                }
            }`);
        const program = this.program = gl.createProgram();
        gl.attachShader(program, vertex); gl.attachShader(program, fragment); gl.linkProgram(program);
        gl.deleteShader(vertex); gl.deleteShader(fragment);
        if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
        gl.useProgram(program);
        this.buffer = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1,1,-1,-1,1,1,1]), gl.STATIC_DRAW);
        const position = gl.getAttribLocation(program, 'position');
        gl.enableVertexAttribArray(position); gl.vertexAttribPointer(position, 2, gl.FLOAT, false, 0, 0);
        this.frame = gl.createTexture(); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.frame);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
        gl.uniform1i(gl.getUniformLocation(program, 'frame'), 0);
        gl.uniform1i(gl.getUniformLocation(program, 'lut'), 1);
        this.textures = new Map();
    }

    apply(canvas, filters, frameFilters = filters, frame = 0) {
        if (!filters.length) return;
        if (!this.canvas) this._init();
        const gl = this.gl;
        // Keep a few recent hover previews, plus every LUT in the current stack.
        for (const preset of this.imported.keys()) {
            if (this.imported.size <= 6) break;
            if (frameFilters.some(filter => filter.preset === preset)) continue;
            this.imported.delete(preset);
            if (this.textures?.has(preset)) {
                gl.deleteTexture(this.textures.get(preset));
                this.textures.delete(preset);
            }
        }
        const {width,height} = canvas, ctx=canvas.getContext('2d');
        const image = gl && width <= this.maxTextureSize && height <= this.maxTextureSize ? null : ctx.getImageData(0,0,width,height);
        for (const filter of filters) {
            const {preset,strength} = filter;
            if (!strength) continue;
            if (preset === 'blur') {
                const radius = Math.round(Math.min(128,Math.max(1,Math.min(width,height)*0.025))*strength);
                if (!radius) continue;
                if (image) {
                    const temp = new Uint8ClampedArray(image.data.length);
                    boxBlurPass(image.data,temp,width,height,radius,false);
                    boxBlurPass(temp,image.data,width,height,radius,true);
                } else {
                    this._renderPass(canvas,width,height,{blurX:radius});
                    this._renderPass(this.canvas,width,height,{blurY:radius});
                }
            } else {
                const spatial = preset === 'sharpen' ? standaloneSharpen : filter.spatial;
                const lut = preset === 'sharpen' ? null : this._lut(preset);
                const colors = lut?.presets[preset];
                if (!colors && preset !== 'sharpen') continue;
                const grain = (spatial?.grain || 0)*strength;
                if (image) {
                    if (spatial?.sharpen) sharpenPortrait(image.data,width,height,...sharpenWeights(spatial,width,height,strength));
                    if (lut) applyLutPixels(image.data,lut,preset,strength);
                    if (grain) finishPixels(image.data,width,height,grain,0,frame);
                } else {
                    this._renderPass(canvas,width,height,{key:preset,size:lut?.size,colors,strength,effects:[0,grain,0],frame,spatial});
                }
            }
            if (!image) {
                ctx.save();
                ctx.resetTransform();
                ctx.globalAlpha = 1;
                ctx.globalCompositeOperation = 'copy';
                ctx.drawImage(this.canvas,0,0);
                ctx.restore();
            }
        }
        if (image) ctx.putImageData(image,0,0);
    }

    _renderPass(source, width, height, {key, size = 0, colors, strength = 1, effects = [0,0,0], frame = 0, spatial, blurX = 0, blurY = 0}) {
        const gl = this.gl;
        if (this.canvas.width !== width) this.canvas.width = width;
        if (this.canvas.height !== height) this.canvas.height = height;
        gl.viewport(0,0,width,height);
        gl.useProgram(this.program);
        gl.activeTexture(gl.TEXTURE1);
        let texture = this.textures.get(key);
        if (colors && (!texture || (key === 'adjust' && this._adjustColors !== colors))) {
            texture ??= gl.createTexture();
            gl.bindTexture(gl.TEXTURE_3D, texture);
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
            gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
            gl.texImage3D(gl.TEXTURE_3D,0,gl.RGB32F,size,size,size,0,gl.RGB,gl.FLOAT,
                colors instanceof Float32Array ? colors : new Float32Array(colors));
            this.textures.set(key, texture);
            if (key === 'adjust') this._adjustColors = colors;
        } else gl.bindTexture(gl.TEXTURE_3D, texture ?? null);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D,this.frame);
        gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
        gl.uniform1f(gl.getUniformLocation(this.program,'size'),size);
        gl.uniform1f(gl.getUniformLocation(this.program,'strength'),strength);
        gl.uniform4f(gl.getUniformLocation(this.program,'effects'),...effects,frame%251);
        gl.uniform2f(gl.getUniformLocation(this.program,'unsharp'),...sharpenWeights(spatial, width, height, strength));
        gl.uniform2i(gl.getUniformLocation(this.program,'blur'),blurX,blurY);
        gl.drawArrays(gl.TRIANGLE_STRIP,0,4);
    }

    adjustedMedia(media, state, frame) {
        if (!this.canvas) this._init();
        const w = media.videoWidth || media.naturalWidth || media.width;
        const h = media.videoHeight || media.naturalHeight || media.height;
        if (!w || !h) return media;
        const cube = adjustmentCube(state), effects = adjustmentEffects(state);
        if (this.gl && w <= this.maxTextureSize && h <= this.maxTextureSize) {
            this._renderPass(media,w,h,{key:'adjust',size:cube.size,colors:cube.presets.adjust,effects,frame});
            return this.canvas;
        }
        const off = this._adjustCanvas ??= document.createElement('canvas');
        if (off.width !== w) off.width = w;
        if (off.height !== h) off.height = h;
        const ctx = off.getContext('2d',{willReadFrequently:true});
        ctx.clearRect(0,0,w,h);
        ctx.drawImage(media,0,0,w,h);
        const image = ctx.getImageData(0,0,w,h);
        sharpenPixels(image.data,w,h,effects[0]);
        applyLutPixels(image.data,cube,'adjust',1);
        finishPixels(image.data,w,h,effects[1],effects[2],frame);
        ctx.putImageData(image,0,0);
        return off;
    }

    dispose() {
        this.refresh = null;
        this.imported.clear();
        const gl=this.gl; if (!gl) return;
        this.textures.forEach(texture=>gl.deleteTexture(texture));
        gl.deleteTexture(this.frame); gl.deleteBuffer(this.buffer); gl.deleteProgram(this.program);
        gl.getExtension('WEBGL_lose_context')?.loseContext();
    }
}

export function applyLutPixels(pixels, data, preset, strength) {
    const colors = data.presets[preset];
    if (!colors || !strength) return;
    const n = data.size, row = 3*n, plane = row*n;
    const low = new Uint8Array(256), fraction = new Float32Array(256);
    for (let v = 0; v < 256; v++) {
        const position = v*(n-1)/255;
        low[v] = Math.min(n-2, Math.floor(position));
        fraction[v] = position-low[v];
    }
    for (let i = 0; i < pixels.length; i+=4) {
        const r=pixels[i], g=pixels[i+1], b=pixels[i+2];
        const base=3*low[r]+row*low[g]+plane*low[b];
        const x=fraction[r], y=fraction[g], z=fraction[b];
        for (let c=0; c<3; c++) {
            const a=base+c, d=a+plane;
            const lower=(colors[a]*(1-x)+colors[a+3]*x)*(1-y)+(colors[a+row]*(1-x)+colors[a+row+3]*x)*y;
            const upper=(colors[d]*(1-x)+colors[d+3]*x)*(1-y)+(colors[d+row]*(1-x)+colors[d+row+3]*x)*y;
            const graded=(lower*(1-z)+upper*z)*255;
            pixels[i+c]=Math.round(pixels[i+c]+(graded-pixels[i+c])*strength);
        }
    }
}
