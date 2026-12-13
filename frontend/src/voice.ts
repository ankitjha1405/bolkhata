import * as VP from './voiceprint'
import { auth } from './api'
import { toDeva } from './deva'

// Chrome Web Speech API wrappers. Languages live here so new ones are one line each.
export const LANGS = {
  hinglish: { label: 'Hinglish', stt: 'hi-IN', tts: 'hi-IN' },
  en: { label: 'English', stt: 'en-IN', tts: 'en-IN' },
} as const
export type Lang = keyof typeof LANGS

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
export const canListen = !!SR

// Chrome runs ONE speech recogniser at a time: starting a new one while the last is still shutting down kills it ("aborted").
// Every start goes through here: stop the previous one, give Chrome a moment, then start.
let active: any = null // eslint-disable-line @typescript-eslint/no-explicit-any
function startOne(r: any, onFail: (e: Error) => void) { // eslint-disable-line @typescript-eslint/no-explicit-any
  const prev = active
  active = r
  const go = () => { if (active !== r) return; try { r.start() } catch (e) { onFail(e as Error) } }
  if (prev && prev !== r) { prev.superseded = true; try { prev.abort() } catch { /* already ended */ } setTimeout(go, 250) } else go() // superseded: don't let it retry and knock this one out
  const end = r.onend
  r.onend = (ev: unknown) => { if (active === r) active = null; end?.(ev) }
}

// Chrome loads voices async; without waiting, it speaks Hindi in the default English voice.
const voicesReady: Promise<SpeechSynthesisVoice[]> = new Promise((res) => {
  if (!('speechSynthesis' in window)) return res([])
  const got = () => speechSynthesis.getVoices().length && res(speechSynthesis.getVoices())
  if (!got()) { speechSynthesis.addEventListener('voiceschanged', got, { once: true }); setTimeout(() => res(speechSynthesis.getVoices()), 1500) }
})

/** Best native Hindi voice: Google हिन्दी (Chrome) > any other hi-IN (e.g. macOS Lekha) > en-IN. */
function pickVoice(vs: SpeechSynthesisVoice[], tag: string) {
  const base = tag.split('-')[0]
  return vs.find((v) => v.lang.replace('_', '-') === tag && /google/i.test(v.name))
    ?? vs.find((v) => v.lang.replace('_', '-') === tag)
    ?? vs.find((v) => v.lang.startsWith(base))
    ?? vs.find((v) => v.lang.replace('_', '-') === 'en-IN')
}

// Consonant skeleton of a word, same for Latin and Devanagari ("aaj"/"आज" -> "j"), to tell our own echo from the user.
const DEV: Record<string, string> = {}
for (const [chars, latin] of [['कखक़ख़', 'k'], ['गघग़', 'g'], ['चछ', 'k'], ['जझज़', 'j'], ['टठतथ', 't'], ['डढदध', 'd'], ['ड़ढ़र', 'r'],
  ['णन', 'n'], ['पफफ़', 'p'], ['बभ', 'b'], ['म', 'm'], ['य', 'y'], ['ल', 'l'], ['व', 'v'], ['शषस', 's'], ['ह', 'h']] as const)
  for (const ch of chars) DEV[ch] = latin
DEV['ं'] = DEV['ँ'] = 'n' // nasal mark, like the n in "entry"
const LAT: Record<string, string> = { c: 'k', q: 'k', w: 'v', z: 'j', x: 's', f: 'p' }
const skel = (w: string) => Array.from(w.toLowerCase())
  .map((ch) => DEV[ch] ?? (/[bcdfghjklmnpqrstvwxyz]/.test(ch) ? LAT[ch] ?? ch : '')).join('')
  .replace(/h/g, '').replace(/y$/, '').replace(/(.)\1+/g, '$1') // h is often dropped/added, final y is a vowel, doubles -> one
const words = (t: string) => t.split(/[^\p{L}\p{M}\p{N}]+/u).map(skel).filter(Boolean)

/** True if what the mic heard is mostly our own TTS coming back through the speakers. */
export function isEcho(heard: string, spoken: string) {
  const h = words(heard), sp = new Set(words(spoken))
  return h.length > 0 && h.filter((w) => sp.has(w)).length / h.length >= 0.6
}

// Sarvam AI voice via our API (key stays on the server). null -> use the browser voice. Off for the session after a 503 (no key).
let sarvamOff = false
let playing: HTMLAudioElement | null = null
/** Stop any voice now: the Sarvam clip and the browser voice. */
export const stopSpeaking = () => { playing?.pause(); speechSynthesis.cancel() }
const clips = new Map<string, string>() // spoken text -> blob URL, so repeated lines play instantly
async function sarvam(text: string, lang: Lang): Promise<HTMLAudioElement | null> {
  if (sarvamOff || !navigator.onLine) return null
  let url = clips.get(lang + text)
  if (!url) {
    try {
      const r = await fetch('/api/tts', { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${auth.token()}` }, body: JSON.stringify({ text, lang }), signal: AbortSignal.timeout(6000) })
      if (r.status === 503) sarvamOff = true
      if (!r.ok) return null
      url = URL.createObjectURL(await r.blob())
      clips.set(lang + text, url)
    } catch { return null }
  }
  return new Audio(url)
}

/** Speak; if `barge` is given, listen meanwhile and cut the voice the moment the user talks (not our echo).
 *  Resolves with what the user said over it ('' if nobody interrupted). */
export async function speak(text: string, lang: Lang, barge?: (partial: string) => void): Promise<string> {
  const voices = await voicesReady
  const said = lang === 'hinglish' ? toDeva(text) : text // Hindi voices read Roman Hinglish as English ("kya" -> "kay")
  const clip = await sarvam(said, lang)
  return new Promise((resolve) => {
    let finished = false
    const done = (t = '') => { if (!finished) { finished = true; resolve(t) } }
    if (!clip && !('speechSynthesis' in window)) return done()
    speechSynthesis.cancel()
    const hush = () => { clip?.pause(); speechSynthesis.cancel() }
    let r: any = null // eslint-disable-line @typescript-eslint/no-explicit-any
    let user = ''
    let interrupted = false
    let measure: () => VP.Print | null = () => null
    if (barge && SR) {
      if (VP.loadProfile()) measure = VP.capture()
      r = new SR()
      r.lang = LANGS[lang].stt
      r.interimResults = true
      r.onresult = (e: any) => { // eslint-disable-line @typescript-eslint/no-explicit-any
        const t = Array.from(e.results as ArrayLike<{ 0: { transcript: string } }>).map((x) => x[0].transcript).join(' ').trim()
        if (!interrupted) {
          const settled = e.results[e.results.length - 1].isFinal ? t : t.split(/\s+/).slice(0, -1).join(' ') // last interim word may be half-heard ("उधार लि")
          if (settled.split(/\s+/).filter(Boolean).length < 2 || isEcho(settled, text)) return // need 2 clear words of real speech to cut our voice
        }
        if (!interrupted) { interrupted = true; hush() } // user is talking: stop speaking now
        user = t
        barge(t)
      }
      r.onerror = () => {}
      r.onend = () => { if (interrupted) { VP.last.print = measure(); done(user) } else measure() } // wait for the user's full sentence
      startOne(r, () => { r = null })
    }
    const finish = () => { if (!interrupted) { try { r?.abort() } catch { /* not started */ } done() } }
    if (clip) {
      playing?.pause(); playing = clip
      clip.onended = clip.onerror = finish
      clip.play().catch(finish)
      return
    }
    const u = new SpeechSynthesisUtterance(said)
    u.lang = LANGS[lang].tts
    const v = pickVoice(voices, u.lang)
    if (v) { u.voice = v; u.lang = v.lang }
    u.rate = 1
    u.onend = u.onerror = finish
    speechSynthesis.speak(u)
    let began = false // some Chrome builds never fire onend: watch the speaking flag instead
    const poll = setInterval(() => { if (speechSynthesis.speaking) began = true; else if (began || Date.now() - t0 > 3000) { clearInterval(poll); finish() } }, 250)
    const t0 = Date.now()
    setTimeout(() => { clearInterval(poll); finish() }, 30000)
  })
}

export type Listener = { stop: () => void }

/** Chrome's other guesses for the last thing heard (best first). The backend picks the one that names a real customer + amount. */
export let lastAlternatives: string[] = []
/** true when the last listen heard something but Chrome was unsure (background chatter, TV): we drop it and ask again. */
export let lastUnclear = false
const MIN_CONFIDENCE = 0.35 // Chrome reports 0..1 per final result; 0 means "not reported" and is accepted

/** Listen once. onPartial gets live text; resolves with final text ('' if nothing heard). Rejects with 'not-allowed' if mic denied. */
export function listen(lang: Lang, onPartial: (t: string) => void, handle: (l: Listener) => void, silenceMs = 0): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new SR()
    r.lang = LANGS[lang].stt
    r.interimResults = true
    r.continuous = true // Chrome otherwise stops at the first short pause (heard only 1-2 words)
    r.maxAlternatives = 5
    let pause: ReturnType<typeof setTimeout> | undefined
    let final = ''
    let conf: number[] = []
    lastAlternatives = []
    lastUnclear = false
    const measure = VP.loadProfile() ? VP.capture() : () => null // owner voice lock: measure this utterance
    VP.last.print = null
    // nobody speaks within silenceMs -> stop and resolve ''
    const quiet = silenceMs ? setTimeout(() => { if (!final) r.stop() }, silenceMs) : undefined
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onresult = (e: any) => {
      const res = Array.from(e.results as ArrayLike<ArrayLike<{ transcript: string; confidence: number }> & { isFinal: boolean }>)
      conf = res.filter((x) => x.isFinal && x[0].confidence > 0).map((x) => x[0].confidence)
      const t = res.map((x) => x[0].transcript).join(' ')
      final = t
      clearTimeout(quiet)
      clearTimeout(pause); pause = setTimeout(() => r.stop(), 2500) // 2.5 s of silence after speech = done (shorter cut people off mid-sentence)
      // guess k = each segment's k-th alternative (falls back to its best)
      lastAlternatives = [...new Set(Array.from({ length: 5 }, (_, k) => res.map((x) => (x[k] ?? x[0]).transcript).join(' ').trim()))]
      onPartial(t)
    }
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    let retried = false
    r.onerror = (e: any) => { // eslint-disable-line @typescript-eslint/no-explicit-any
      if (e.error === 'aborted' && (r.superseded || stopped)) return resolve(final.trim()) // we replaced/stopped it on purpose
      if (e.error === 'aborted' && !retried && !final) { retried = true; aborted = true; setTimeout(() => startOne(r, reject), 300); return } // knocked out by another recogniser: try once more
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') reject(new Error('not-allowed'))
      else if (e.error === 'no-speech') resolve('')
      else reject(new Error(e.error))
    }
    let aborted = false
    r.onend = () => {
      if (aborted) { aborted = false; return } // a retry is starting; this end belongs to the aborted run
      VP.last.print = measure()
      const avg = conf.length ? conf.reduce((a, b) => a + b, 0) / conf.length : 1
      if (final.trim() && avg < MIN_CONFIDENCE) { lastUnclear = true; return resolve('') }
      resolve(final.trim())
    }
    let stopped = false
    startOne(r, reject)
    handle({ stop: () => { stopped = true; r.stop() } })
  })
}

const WAKE = /\b(bol ?kh?ata|bolkhata|bol kata|bole khata|बोल ?खाता|बोलखाता)\b[\s,.!]*/i

/** Hands-free: listen continuously for "Bol Khata". onWake gets whatever was said after it ('' if nothing). */
export function wake(lang: Lang, onWake: (rest: string) => void): Listener {
  let on = true
  let r: any // eslint-disable-line @typescript-eslint/no-explicit-any
  const run = () => {
    if (!on || !SR) return
    r = new SR()
    r.lang = LANGS[lang].stt
    r.continuous = true
    r.interimResults = false
    r.onresult = (e: any) => { // eslint-disable-line @typescript-eslint/no-explicit-any
      const t: string = e.results[e.results.length - 1][0].transcript
      const m = t.match(WAKE)
      if (m) { on = false; r.stop(); onWake(t.slice((m.index ?? 0) + m[0].length).trim()) }
    }
    r.onend = () => setTimeout(run, 300) // Chrome stops after silence; keep listening
    r.onerror = () => {}
    startOne(r, () => {})
  }
  run()
  return { stop: () => { on = false; r?.stop() } }
}
