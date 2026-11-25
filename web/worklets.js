// AudioWorklet processors for Saathi.
//  - "capture": mic (context rate, usually 48k) -> optional plant-noise mix -> 16 kHz PCM16 chunks
//  - "player":  24 kHz PCM16 from Gemini -> speakers, with instant flush on barge-in

class PlantNoise {
  // Synthetic shop-floor noise: brown noise + mains hum harmonics + periodic press "thump" + compressor hiss.
  constructor(rate) {
    this.rate = rate; this.t = 0; this.brown = 0; this.thumpEnv = 0; this.nextThump = rate * 1.5;
  }
  sample() {
    const w = Math.random() * 2 - 1;
    this.brown = (this.brown + 0.02 * w) / 1.02;
    const ph = (2 * Math.PI * this.t) / this.rate;
    const hum = 0.35 * Math.sin(50 * ph) + 0.2 * Math.sin(100 * ph) + 0.08 * Math.sin(150 * ph + 1);
    if (--this.nextThump <= 0) { this.thumpEnv = 1; this.nextThump = this.rate * (2.2 + Math.random() * 1.5); }
    this.thumpEnv *= 0.9993;
    const thump = this.thumpEnv * (0.9 * Math.sin(2 * Math.PI * 70 * this.t / this.rate) + 0.5 * w);
    const hiss = 0.12 * w;
    this.t++;
    return 3.2 * this.brown + 0.25 * hum + 0.6 * thump + hiss;
  }
}

class CaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.acc = 0; this.accN = 0; this.pos = 0;
    this.out = new Int16Array(640); this.outN = 0; // 40 ms @16k
    this.noiseGain = 0; this.noise = new PlantNoise(sampleRate);
    this.rmsAcc = 0; this.rmsN = 0;
    this.port.onmessage = (e) => { if (e.data.noiseGain !== undefined) this.noiseGain = e.data.noiseGain; };
  }
  process(inputs, outputs) {
    const ch = inputs[0] && inputs[0][0];
    const mon = outputs[0] && outputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      const clean = ch[i];
      this.rmsAcc += clean * clean; this.rmsN++;
      let s = clean;
      if (this.noiseGain > 0) {
        const n = this.noise.sample() * this.noiseGain;
        s += n;
        if (mon) mon[i] = n * 0.5; // let the room hear the injected noise
      }
      // box-filter decimation to 16 kHz (adequate anti-alias for speech)
      this.acc += s; this.accN++; this.pos += 1;
      if (this.pos >= this.ratio) {
        this.pos -= this.ratio;
        const v = Math.max(-1, Math.min(1, this.acc / this.accN));
        this.out[this.outN++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        this.acc = 0; this.accN = 0;
        if (this.outN === this.out.length) {
          const rms = Math.sqrt(this.rmsAcc / Math.max(1, this.rmsN));
          this.port.postMessage({ pcm: this.out.buffer, rms }, [this.out.buffer]);
          this.out = new Int16Array(640); this.outN = 0; this.rmsAcc = 0; this.rmsN = 0;
        }
      }
    }
    return true;
  }
}

class PlayerProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(24000 * 120); // 2 min ring
    this.r = 0; this.w = 0; this.playing = false; this.levelAcc = 0; this.levelN = 0;
    this.port.onmessage = (e) => {
      if (e.data === "clear") { this.r = this.w = 0; this.playing = false; return; }
      const pcm = new Int16Array(e.data);
      for (let i = 0; i < pcm.length; i++) {
        this.buf[this.w % this.buf.length] = pcm[i] / 0x8000; this.w++;
      }
    };
  }
  process(_, outputs) {
    const out = outputs[0][0];
    const avail = this.w - this.r;
    // small jitter buffer (~60 ms) before starting a fresh utterance
    if (!this.playing && avail > 1440) this.playing = true;
    for (let i = 0; i < out.length; i++) {
      if (this.playing && this.r < this.w) {
        const v = this.buf[this.r % this.buf.length]; this.r++;
        out[i] = v; this.levelAcc += v * v; this.levelN++;
      } else { out[i] = 0; if (this.playing && this.r >= this.w) this.playing = false; }
    }
    if (this.levelN >= 2400) {
      this.port.postMessage({ level: Math.sqrt(this.levelAcc / this.levelN), queuedMs: ((this.w - this.r) / 24) | 0 });
      this.levelAcc = 0; this.levelN = 0;
    }
    return true;
  }
}

registerProcessor("capture", CaptureProcessor);
registerProcessor("player", PlayerProcessor);
