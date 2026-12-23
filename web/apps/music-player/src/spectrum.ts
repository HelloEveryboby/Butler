/**
 * 频谱条。
 *
 * 两条路：能拿到 WebAudio 分析器就画真频谱；拿不到（某些 WebView 会拒绝
 * createMediaElementSource）就用时间的正弦假装一下——至少让「在放」这件事有反馈。
 * 暂停时不画：留白比一排静止的方块安静。
 */

const BARS = 42;
const GAP = 3;

export class Spectrum {
  private readonly ctx: CanvasRenderingContext2D;
  private analyser: AnalyserNode | null = null;
  private audioCtx: AudioContext | null = null;
  private graphTried = false;
  private playing = false;
  private frame = 0;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly audio: HTMLAudioElement,
  ) {
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("这台机器没有 canvas 2d");
    this.ctx = ctx;
    this.resize();
  }

  /** 只建一次音频图：createMediaElementSource 对同一个 <audio> 只能调用一次 */
  private initGraph(): void {
    if (this.graphTried) return;
    this.graphTried = true;
    try {
      const Ctor = window.AudioContext ?? window.webkitAudioContext;
      if (!Ctor) return;
      const ctx = new Ctor();
      const source = ctx.createMediaElementSource(this.audio);
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 128;
      analyser.smoothingTimeConstant = 0.78;
      source.connect(analyser);
      analyser.connect(ctx.destination);
      this.audioCtx = ctx;
      this.analyser = analyser;
    } catch {
      this.analyser = null;
    }
  }

  setPlaying(playing: boolean): void {
    this.playing = playing;
    if (playing) {
      this.initGraph();
      if (this.audioCtx && this.audioCtx.state === "suspended") void this.audioCtx.resume();
      this.start();
    } else {
      cancelAnimationFrame(this.frame);
      this.draw();
    }
  }

  resize(): void {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.max(1, Math.round(rect.width * dpr));
    this.canvas.height = Math.max(1, Math.round(rect.height * dpr));
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  private start(): void {
    cancelAnimationFrame(this.frame);
    const loop = () => {
      this.draw();
      if (this.playing) this.frame = requestAnimationFrame(loop);
    };
    this.frame = requestAnimationFrame(loop);
  }

  draw(): void {
    const rect = this.canvas.getBoundingClientRect();
    const w = rect.width || 300;
    const h = rect.height || 52;
    const { ctx } = this;
    ctx.clearRect(0, 0, w, h);

    const style = getComputedStyle(document.documentElement);
    const accent = style.getPropertyValue("--accent").trim() || "#c8a96a";
    const accent2 = style.getPropertyValue("--accent-2").trim() || accent;

    let values: number[] | null = null;
    let peak = 0;
    if (this.analyser) {
      const data = new Uint8Array(this.analyser.frequencyBinCount);
      this.analyser.getByteFrequencyData(data);
      const usable = Math.floor(data.length * 0.72);
      const collected: number[] = [];
      for (let i = 0; i < BARS; i += 1) {
        const index = Math.floor((i / BARS) * usable);
        const value = data[index] / 255;
        peak = Math.max(peak, value);
        collected.push(value);
      }
      values = collected;
    }

    // 判据两条：峰值够大，且够宽的频段都有能量。只有几根低频柱在动，通常说明
    // 这台机器根本没把声音送到分析器（无声卡 / WebView 拒绝），那就整条退回时间波形。
    const coverage = values ? values.filter((v) => v >= 0.04).length : 0;
    const useReal = values !== null && peak >= 0.08 && coverage >= BARS * 0.4;
    if (!useReal && !this.playing) return;

    const barWidth = Math.max(2, (w - GAP * (BARS - 1)) / BARS);
    const now = performance.now() / 1000;
    for (let i = 0; i < BARS; i += 1) {
      const fake = 0.3 + 0.22 * Math.sin(i * 0.6 + now * 3.1) + 0.12 * Math.sin(i * 1.9 - now * 1.7);
      const real = useReal && values ? (values[i] ?? 0) : 0;
      if (useReal && real < 0.03) continue;
      const level = useReal ? real : Math.max(0.05, fake);
      const barHeight = Math.max(3, level * h * 0.95);
      const x = i * (barWidth + GAP);
      const y = h - barHeight;

      const gradient = ctx.createLinearGradient(0, h, 0, y);
      gradient.addColorStop(0, accent);
      gradient.addColorStop(1, accent2);
      ctx.fillStyle = gradient;
      ctx.globalAlpha = useReal ? 0.9 : 0.42;
      ctx.beginPath();
      ctx.roundRect(x, y, barWidth, barHeight, barWidth / 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }
}
