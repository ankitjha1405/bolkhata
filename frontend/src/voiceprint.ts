// Owner voice lock, fully in the browser (no keys, no server).
// Each utterance -> a "voiceprint": mean + spread of 12 MFCC-style coefficients over the voiced frames.
// shortcut: this is a lightweight similarity check, not bank-grade speaker verification. A recording of the owner
// or a very similar voice can pass, and a noisy shop can cause false rejects. Upgrade to an on-device speaker
// embedding model (e.g. ECAPA via ONNX) if it must resist deliberate spoofing.

export type Print = number[]
export type Profile = { center: Print; spread: Print; threshold: number; samples: number }

const KEY = 'voiceProfile'
const BANDS = 26, COEFFS = 12

let stream: MediaStream | null = null
let ctx: AudioContext | null = null

async function ensure() {
  stream ??= await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
  ctx ??= new AudioContext()
  if (ctx.state === 'suspended') await ctx.resume()
  return { stream, ctx }
}

const mel = (f: number) => 2595 * Math.log10(1 + f / 700)
const imel = (m: number) => 700 * (10 ** (m / 2595) - 1)

/** Start measuring the mic. Call the returned function when the utterance ends; it gives the voiceprint (null if too little speech). */
export function capture(): () => Print | null {
  let stopFn: () => Print | null = () => null
  let frames: number[][] = []
  let timer = 0
  let floor = Infinity
  const ready = ensure().then(({ stream, ctx }) => {
    const src = ctx.createMediaStreamSource(stream)
    const an = ctx.createAnalyser()
    an.fftSize = 2048
    src.connect(an)
    const bins = new Float32Array(an.frequencyBinCount)
    const hz = ctx.sampleRate / an.fftSize
    // triangular mel filterbank 100-4000 Hz (speech band)
    const edges = Array.from({ length: BANDS + 2 }, (_, i) => imel(mel(100) + (i * (mel(4000) - mel(100))) / (BANDS + 1)) / hz)
    timer = window.setInterval(() => {
      an.getFloatFrequencyData(bins)
      const band = new Array(BANDS).fill(1e-10)
      for (let b = 0; b < BANDS; b++)
        for (let k = Math.floor(edges[b]); k <= Math.ceil(edges[b + 2]); k++) {
          const w = k < edges[b + 1] ? (k - edges[b]) / (edges[b + 1] - edges[b]) : (edges[b + 2] - k) / (edges[b + 2] - edges[b + 1])
          if (w > 0) band[b] += w * 10 ** (bins[k] / 10)
        }
      const logE = band.map((e) => Math.log(e))
      const energy = logE.reduce((a, b) => a + b, 0) / BANDS
      floor = Math.min(floor, energy)
      if (energy < floor + 2.5) return // silence / background: only voiced frames count
      // DCT-II of log band energies; skip c0 (loudness) so distance from the mic doesn't matter
      frames.push(Array.from({ length: COEFFS }, (_, n) => logE.reduce((s, e, b) => s + e * Math.cos((Math.PI * (n + 1) * (b + 0.5)) / BANDS), 0)))
    }, 16)
    stopFn = () => {
      clearInterval(timer); src.disconnect()
      const f = frames; frames = []
      if (f.length < 25) return null // < ~0.4 s of speech
      const mean = Array.from({ length: COEFFS }, (_, i) => f.reduce((s, x) => s + x[i], 0) / f.length)
      const std = mean.map((m, i) => Math.sqrt(f.reduce((s, x) => s + (x[i] - m) ** 2, 0) / f.length))
      return [...mean, ...std]
    }
  }).catch(() => { stopFn = () => null })
  return () => { void ready; return stopFn() }
}

/** Distance of a print from the profile (lower = more like the owner). */
export function score(p: Print, prof: Profile) {
  return Math.sqrt(p.reduce((s, x, i) => s + ((x - prof.center[i]) / prof.spread[i]) ** 2, 0) / p.length)
}

/** Build a profile from 3+ owner recordings. Threshold comes from how much the owner's own samples vary. */
export function enroll(prints: Print[]): Profile {
  const n = prints.length, dims = prints[0].length
  const center = Array.from({ length: dims }, (_, i) => prints.reduce((s, p) => s + p[i], 0) / n)
  const avgMag = center.reduce((s, x) => s + Math.abs(x), 0) / dims
  const spread = center.map((c, i) => Math.max(Math.sqrt(prints.reduce((s, p) => s + (p[i] - c) ** 2, 0) / n), 0.08 * avgMag, 0.5))
  const base = { center, spread, threshold: 0, samples: n }
  // leave-one-out: how far is each owner sample from a profile built without it
  const loo = prints.map((p, j) => {
    const rest = prints.filter((_, k) => k !== j)
    const c = Array.from({ length: dims }, (_, i) => rest.reduce((s, q) => s + q[i], 0) / rest.length)
    return score(p, { ...base, center: c })
  })
  return { ...base, threshold: Math.max(...loo) * 1.6 + 0.6 }
}

export const loadProfile = (): Profile | null => { try { return JSON.parse(localStorage.getItem(KEY) || 'null') } catch { return null } }
export const saveProfile = (p: Profile | null) => { try { p ? localStorage.setItem(KEY, JSON.stringify(p)) : localStorage.removeItem(KEY) } catch { /* private mode */ } }

/** Last finished utterance's print, set by voice.ts */
export const last: { print: Print | null } = { print: null }

/** true = owner (or lock off), false = a different voice. strict: too little speech to measure also fails
 *  (used for the entry sentence; a short "haan" with no print is allowed). */
export function isOwner(strict = false, prof = loadProfile()): boolean {
  if (!prof) return true
  if (!last.print) return !strict
  return score(last.print, prof) <= prof.threshold
}
