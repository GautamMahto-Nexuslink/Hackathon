// Reusable Gemini Live voice session (16 kHz mic capture -> server -> 24 kHz audio playback), used by the AI registration page.
export class VoiceSession {
  constructor({ mode = "assistant", onEvent = () => {}, onStatus = () => {}, opts = () => ({}) } = {}) {
    Object.assign(this, { mode, onEvent, onStatus, opts, ws: null, connected: false, micOn: false, sessionId: "" });
    this.playCtx = this.player = this.capCtx = this.cap = this.stream = null;
    this.speaking = false;
  }

  async connect() {
    if (this.connected && this.ws?.readyState === 1) return;
    if (!this.playCtx) {
      this.playCtx = new AudioContext({ sampleRate: 24000 });
      await this.playCtx.audioWorklet.addModule("/static/worklets.js");
      this.player = new AudioWorkletNode(this.playCtx, "player");
      this.player.connect(this.playCtx.destination);
      this.player.port.onmessage = (e) => { const sp = e.data.queuedMs > 0 || e.data.level > 0.005; if (sp !== this.speaking) { this.speaking = sp; this.onEvent({ type: "speaking", value: sp }); } };
    }
    if (this.playCtx.state === "suspended") await this.playCtx.resume();
    await new Promise((resolve, reject) => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      this.ws = new WebSocket(`${proto}://${location.host}/ws`);
      this.ws.binaryType = "arraybuffer";
      this.ws.onopen = () => { this.ws.send(JSON.stringify({ mode: this.mode, ...this.opts() })); this.connected = true; resolve(); };
      this.ws.onerror = () => reject(new Error("Could not connect to the voice server"));
      this.ws.onmessage = (ev) => {
        if (ev.data instanceof ArrayBuffer) { this.player?.port.postMessage(ev.data, [ev.data]); return; }
        const m = JSON.parse(ev.data);
        if (m.type === "hello") this.sessionId = m.session_id;
        if (m.type === "interrupted") this.player?.port.postMessage("clear");
        if (m.type === "status") this.onStatus(m);
        this.onEvent(m);
      };
      this.ws.onclose = () => { this.connected = false; this.stopMic(); this.onStatus({ state: "offline" }); };
    });
  }

  send(obj) { if (this.ws?.readyState === 1) this.ws.send(JSON.stringify(obj)); }

  async sendText(text) { await this.connect(); this.send({ type: "text", text }); }

  async startMic() {
    await this.connect();
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    this.capCtx = new AudioContext();
    await this.capCtx.audioWorklet.addModule("/static/worklets.js");
    this.cap = new AudioWorkletNode(this.capCtx, "capture");
    this.capCtx.createMediaStreamSource(this.stream).connect(this.cap);
    this.cap.connect(this.capCtx.destination);
    this.cap.port.onmessage = (e) => { if (this.ws?.readyState === 1) this.ws.send(e.data.pcm); this.onEvent({ type: "mic_level", rms: e.data.rms }); };
    this.micOn = true;
  }

  stopMic() {
    this.micOn = false;
    this.stream?.getTracks().forEach((t) => t.stop());
    try { this.capCtx?.close(); } catch {}
    this.capCtx = null; this.stream = null;
  }

  stopResponse() { this.player?.port.postMessage("clear"); this.send({ type: "stop_response" }); }

  end() {
    this.stopMic();
    try { if (this.ws?.readyState === 1) { this.send({ type: "stop" }); this.ws.close(); } } catch {}
    this.connected = false;
    this.player?.port.postMessage("clear");
  }
}
