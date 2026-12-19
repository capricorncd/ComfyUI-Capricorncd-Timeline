import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { registerHooks } from 'node:module';
registerHooks({
  resolve(specifier, context, next) {
    if (specifier.includes('i18n/timeline_widget.js')) {
      return {url:'data:text/javascript,export const t = key => key;',shortCircuit:true};
    }
    return next(specifier, context);
  },
});
const { AudioEnvelope, migrateAudioFades, normalizeVolumePoints, volumeAt } = await import('../js/timeline/AudioEnvelope.js');

const points = migrateAudioFades([], 2, 5, 1, 2);
assert.deepEqual(points, [
  {source_ms:2000,gain:0}, {source_ms:3000,gain:1},
  {source_ms:5000,gain:1}, {source_ms:7000,gain:0},
]);
assert.equal(volumeAt(points, 2500), 0.5);
assert.equal(volumeAt(points, 6000), 0.5);
assert.deepEqual(migrateAudioFades(points, 2, 5, 0, 0), points);
assert.deepEqual(normalizeVolumePoints(JSON.parse(JSON.stringify(points))), points);
const overlapping = migrateAudioFades([], 0, 2, 2, 2);
assert.equal(volumeAt(overlapping, 1000), 1);
assert.equal(volumeAt(overlapping, 1500), 0.5);

class Element {
  constructor() { this.children=[]; this.handlers={}; this.dataset={}; this.classList={add(){}}; }
  setAttribute(k,v) { if(k==='data-point') this.dataset.point=v; this[k]=v; }
  appendChild(el) { this.children.push(el); }
  replaceChildren() { this.children=[]; }
  addEventListener(k,fn) { this.handlers[k]=fn; }
  removeEventListener(k) { delete this.handlers[k]; }
  getBoundingClientRect() { return {left:0,top:0,width:500,height:100}; }
}
globalThis.document={createElementNS:()=>new Element(),documentElement:new Element()};
globalThis.window=new Element();
const events=[];
const timeline={pixelsPerSecond:100,selectClip(){},emit:(name)=>events.push(name)};
const clip={sourceOffset:2,duration:5,track:{timeline,locked:false}};
const envelope=new AudioEnvelope(clip,new Element());
assert.equal(envelope.svg.children[0].points, '0,50 1000,50');
const event=(x,y,target={dataset:{}})=>({button:0,clientX:x,clientY:y,target,stopPropagation(){},preventDefault(){}});
envelope.svg.handlers.dblclick(event(250,50));
assert.equal(envelope.points.length,3);
assert.equal(envelope.selected.source_ms,4500);
envelope.svg.handlers.mousedown(event(250,50,{dataset:{point:'1'}}));
window.handlers.mousemove(event(250,43.5));
assert.equal(envelope.selected.gain,1.52);
assert(envelope.svg.children.some(el=>el.class==='tl-volume-guide'));
window.handlers.mousemove(event(250,0));
assert.equal(envelope.selected.gain,5);
window.handlers.mousemove(event(250,100));
assert.equal(envelope.selected.gain,0);
window.handlers.mousemove(event(250,49));
assert.equal(envelope.selected.gain,1);
window.handlers.mouseup(event(250,49));
assert.equal(envelope.deleteSelected(),true);
assert.equal(envelope.points.length,2);
assert.equal(envelope.deleteSelected(),false);
clip.track.locked=true;
envelope.svg.handlers.dblclick(event(200,50));
assert.equal(envelope.points.length,2);
assert.equal(events.filter(e=>e==='clip:volumeend').length,3);
envelope.points=[{source_ms:2000,gain:0},{source_ms:7000,gain:5}];
envelope.render();
assert.equal(envelope.svg.children[0].points,'0,100 0,100 200,50 1000,0 1000,0');
console.log('Audio envelope migration, serialization and interaction tests passed');

clip.track.locked = false;
envelope.selected = envelope.points[0];
envelope.selected.gain = 1;
const sourceMs = envelope.selected.source_ms;
let beforeEvents = events.length;
assert.equal(envelope.nudgeSelected(0.01), true);
assert.equal(envelope.selected.gain, 1.01, 'Fine adjustment bypasses unity snap');
assert.deepEqual(events.slice(beforeEvents), ['clip:volumestart', 'clip:volumeend']);
envelope.nudgeSelected(-0.01);
assert.equal(envelope.selected.gain, 1);
assert.equal(envelope.selected.source_ms, sourceMs);
for (const gain of [0, 5]) {
  envelope.selected.gain = gain;
  beforeEvents = events.length;
  envelope.nudgeSelected(gain === 0 ? -0.01 : 0.01);
  assert.equal(envelope.selected.gain, gain);
  assert.equal(events.length, beforeEvents, 'Bounds do not add undo entries');
}
clip.track.locked = true;
envelope.nudgeSelected(-0.01);
assert.equal(envelope.selected.gain, 5);
envelope.selected = null;
assert.equal(envelope.nudgeSelected(0.01), false);
console.log('Audio point nudging: 1% steps, no snap, unchanged time, undo events and bounds passed');

const timelineSource = readFileSync(new URL('../js/timeline/Timeline.js', import.meta.url), 'utf8');
const keyStart = timelineSource.indexOf('    this.handleKey = (e) => {');
const keyEnd = timelineSource.indexOf('\n    };', keyStart) + '\n    };'.length;
const keyTimeline = {getSelectedClips:()=>[{audioEnvelope:envelope}]};
new Function(timelineSource.slice(keyStart, keyEnd)).call(keyTimeline);
clip.track.locked = false;
envelope.selected = envelope.points[0];
envelope.selected.gain = 1;
const keyEvent = (code, extra={}) => ({code,preventDefault(){this.consumed=true;},stopPropagation(){},...extra});
for (const [code, gain] of [['ArrowUp',1.01],['ArrowDown',1]]) {
  const key = keyEvent(code);
  keyTimeline.handleKey(key);
  assert.equal(envelope.selected.gain, gain);
  assert(key.consumed, 'Handled volume arrows must not scroll the panel');
}
keyTimeline.handleKey(keyEvent('ArrowUp',{ctrlKey:true}));
assert.equal(envelope.selected.gain, 1);
envelope.selected = null;
const unselectedKey = keyEvent('ArrowUp');
keyTimeline.handleKey(unselectedKey);
assert(!unselectedKey.consumed, 'No point selected leaves arrow keys untouched');

const { Clip } = await import('../js/timeline/Clip.js');
const wave = { _waveform: [0.2, 1], sourceOffset: 2, duration: 2, playbackRate: 1,
  _visibleWavePeaks: () => [0.2, 1], _waveBarCount: () => 2, audioEnvelope: { points: [] } };
const svg = new Element();
Clip.prototype._paintWaveform.call(wave, svg);
const barHeight = () => -Number(svg.children[0].children[0].d.match(/^M0\.5,1v([^M]+)/)[1]);
const originalHeight = barHeight();
wave.audioEnvelope.points = [{ source_ms: 2000, gain: 2 }, { source_ms: 4000, gain: 2 }];
Clip.prototype._paintWaveform.call(wave, svg);
assert(barHeight() > originalHeight, 'boosted audio must have taller waveform bars');
wave.audioEnvelope.points = [{ source_ms: 2000, gain: 0 }];
Clip.prototype._paintWaveform.call(wave, svg);
assert(barHeight() === 0, 'silence must sit on the baseline');

const levels = [0.1, 10 ** (-6.1 / 20), 10 ** (-6 / 20), 0.99, 1, 1.2];
wave._waveform = levels;
wave._visibleWavePeaks = () => wave._waveform;
wave.audioEnvelope.points = [];
const coloredBars = name => {
  const path = svg.children[0].children.find(p => p.class === name);
  return Array.from((path?.d || '').matchAll(/M([\d.]+),/g), match => Number(match[1]) - 0.5);
};
Clip.prototype._paintWaveform.call(wave, svg);
assert.deepEqual(coloredBars('tl-wave-warning'), [2,3,4,5], 'Highlight the portion from -6 dBFS');
assert.deepEqual(coloredBars('tl-wave-clip'), [4,5], 'Mark peaks at or above full scale');
wave.waveformVolume = 0.4;
Clip.prototype._paintWaveform.call(wave, svg);
assert.deepEqual(coloredBars('tl-wave-warning'), [], 'Clip attenuation clears the highlight');
wave._waveform = [0.25];
wave.waveformVolume = 1;
Clip.prototype._paintWaveform.call(wave, svg);
assert.deepEqual(coloredBars('tl-wave-warning'), [], 'Quiet sources stay quiet even at their maximum');
wave.audioEnvelope.points = [{source_ms:2000, gain:4}];
Clip.prototype._paintWaveform.call(wave, svg);
assert.deepEqual(coloredBars('tl-wave-clip'), [0], 'Envelope boosts can reach full scale');
wave._waveform = [];
Clip.prototype._paintWaveform.call(wave, svg);
assert.equal(svg.children.length, 0, 'Undecoded audio cannot display fictitious peaks');

const overview = { _waveform: [0, 0.8, 0, 0], sourceDuration: 4, sourceOffset: 0, duration: 4, playbackRate: 1 };
assert.deepEqual(Clip.prototype._visibleWavePeaks.call(overview, 8), [0, 0, 0.8, 0.8, 0, 0, 0, 0]);
assert.deepEqual(Clip.prototype._visibleWavePeaks.call(overview, 2), [0.8, 0]);
assert.equal(Clip.prototype._waveBarCount.call({duration: 60, track: {timeline: {pixelsPerSecond: 40}}}), 1200);
