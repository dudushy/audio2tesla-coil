import { pitchHz } from './music';

/** Oscilador de onda quadrada (duty 50%) com volume próprio, o mesmo timbre do WAV gerado. */
export interface Voice {
  osc: OscillatorNode;
  gain: GainNode;
}

/** Constante de tempo (s) das mudanças de volume: curta o bastante para soar na hora e longa o bastante para não estalar. */
export const RAMP = 0.002;

export function squareVoice(ctx: AudioContext, pitch: number): Voice {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  osc.type = 'square';
  osc.frequency.value = pitchHz(pitch);
  gain.gain.value = 0;
  osc.connect(gain).connect(ctx.destination);
  return { osc, gain };
}

export function setLevel(voice: Voice, value: number, at: number): void {
  voice.gain.gain.cancelScheduledValues(at);
  voice.gain.gain.setTargetAtTime(value, at, RAMP);
}

export function release(ctx: AudioContext, voice: Voice): void {
  setLevel(voice, 0, ctx.currentTime);
  voice.osc.stop(ctx.currentTime + 0.03);
}
