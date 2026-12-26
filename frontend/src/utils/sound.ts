// Tactile Web Audio sound synthesizer (zero external audio files needed)

let audioCtx: AudioContext | null = null;

function getCtx(): AudioContext | null {
  if (typeof window === "undefined") return null;
  if (!audioCtx) {
    const Ctor = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!Ctor) return null;
    audioCtx = new Ctor();
  }
  if (audioCtx.state === "suspended") {
    audioCtx.resume().catch(() => {});
  }
  return audioCtx;
}

function playTone(
  freq: number,
  duration: number,
  gainPeak: number,
  type: OscillatorType = "triangle",
  delay = 0,
  freqEnd?: number
) {
  const ctx = getCtx();
  if (!ctx) return;
  const now = ctx.currentTime + delay;
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, now);
  if (freqEnd !== undefined) {
    osc.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), now + duration);
  }
  gain.gain.setValueAtTime(0.0001, now);
  gain.gain.linearRampToValueAtTime(gainPeak, now + 0.008);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);
  osc.connect(gain);
  gain.connect(ctx.destination);
  osc.start(now);
  osc.stop(now + duration + 0.02);
}

function playNoiseClick(duration: number, gainPeak: number, filterFreq: number, delay = 0) {
  const ctx = getCtx();
  if (!ctx) return;
  const now = ctx.currentTime + delay;
  const bufferSize = Math.floor(ctx.sampleRate * duration);
  const buffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
  const data = buffer.getChannelData(0);
  for (let i = 0; i < bufferSize; i++) {
    data[i] = (Math.random() * 2 - 1) * Math.exp(-i / (bufferSize * 0.25));
  }
  const source = ctx.createBufferSource();
  source.buffer = buffer;

  const filter = ctx.createBiquadFilter();
  filter.type = "bandpass";
  filter.frequency.setValueAtTime(filterFreq, now);
  filter.Q.setValueAtTime(1.8, now);

  const gain = ctx.createGain();
  gain.gain.setValueAtTime(gainPeak, now);
  gain.gain.exponentialRampToValueAtTime(0.0001, now + duration);

  source.connect(filter);
  filter.connect(gain);
  gain.connect(ctx.destination);
  source.start(now);
}

export function playMoveSound(
  opts: {
    san?: string | null;
    classification?: string | null;
    enabled: boolean;
  }
): void {
  if (!opts.enabled) return;
  const san = opts.san || "";
  const cls = opts.classification || "";

  if (cls === "brilliant") {
    // Crisp major-7th chime
    playTone(523.25, 0.28, 0.07, "sine", 0);
    playTone(659.25, 0.28, 0.06, "sine", 0.045);
    playTone(783.99, 0.34, 0.06, "sine", 0.09);
    playTone(987.77, 0.42, 0.05, "sine", 0.14);
    return;
  }

  if (cls === "great") {
    playTone(587.33, 0.16, 0.055, "sine", 0);
    playTone(880.0, 0.24, 0.055, "sine", 0.06);
    return;
  }

  if (cls === "blunder") {
    playNoiseClick(0.055, 0.09, 320);
    playTone(170, 0.26, 0.075, "triangle", 0, 92);
    return;
  }

  if (san.includes("#")) {
    playNoiseClick(0.06, 0.14, 900);
    playTone(440, 0.35, 0.06, "triangle", 0.03);
    playTone(554.37, 0.4, 0.05, "triangle", 0.07);
    return;
  }

  if (san.includes("+")) {
    playNoiseClick(0.05, 0.12, 1100);
    playTone(740, 0.14, 0.05, "sine", 0.02, 660);
    return;
  }

  if (san.startsWith("O-O")) {
    playNoiseClick(0.04, 0.12, 620, 0);
    playTone(230, 0.05, 0.06, "triangle", 0, 140);
    playNoiseClick(0.045, 0.13, 720, 0.085);
    playTone(270, 0.05, 0.06, "triangle", 0.085, 160);
    return;
  }

  if (san.includes("x")) {
    playNoiseClick(0.06, 0.18, 950);
    playTone(195, 0.07, 0.09, "triangle", 0, 110);
    return;
  }

  // Standard wooden click
  playNoiseClick(0.042, 0.12, 680);
  playTone(240, 0.05, 0.065, "triangle", 0, 140);
}

export function playSuccessSound(enabled: boolean): void {
  if (!enabled) return;
  playTone(523.25, 0.16, 0.055, "sine", 0);
  playTone(659.25, 0.22, 0.055, "sine", 0.07);
}

export function playErrorSound(enabled: boolean): void {
  if (!enabled) return;
  playTone(210, 0.16, 0.06, "sawtooth", 0, 150);
}

export function playReviewCompleteSound(enabled: boolean): void {
  if (!enabled) return;
  playTone(440, 0.24, 0.045, "sine", 0);
  playTone(554.37, 0.26, 0.045, "sine", 0.06);
  playTone(659.25, 0.34, 0.045, "sine", 0.12);
}
