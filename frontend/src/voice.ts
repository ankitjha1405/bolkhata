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
  ear.speaking = `${text} ${said}`
  return new Promise((resolve) => {
    let finished = false
    const done = (t = '') => { if (!finished) { finished = true; ear.speaking = ''; resolve(t) } }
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

export type Listener = { stop: () => void; cancel?: () => void }

/** Chrome's other guesses for the last thing heard (best first). The backend picks the one that names a real customer + amount. */
export let lastAlternatives: string[] = []
/** true when the last listen heard something but Chrome was unsure (background chatter, TV): we drop it and ask again. */
export let lastUnclear = false
const MIN_CONFIDENCE = 0.35 // Chrome reports 0..1 per final result; 0 means "not reported" and is accepted

/** The ear: ONE continuous recogniser for the whole conversation (no stop/start churn, which made Chrome refuse the mic).
 *  It keeps listening while BolKhata speaks: its own voice coming back is ignored (isEcho), real speech cuts the voice.
 *  An utterance ends after 2.5 s of silence and goes to whoever is waiting (listen), else waits in a queue. */
type Res = ArrayLike<ArrayLike<{ transcript: string; confidence: number }> & { isFinal: boolean }>
const ear = {
  r: null as any, on: false, lang: 'hinglish' as Lang, speaking: '', base: 0, // eslint-disable-line @typescript-eslint/no-explicit-any
  waiter: null as null | ((t: string) => void), partial: null as null | ((t: string) => void), queue: [] as string[],
  timer: undefined as ReturnType<typeof setTimeout> | undefined, text: '', measure: null as null | (() => VP.Print | null), fail: null as null | ((e: Error) => void),
}
function earDeliver() {
  const t = ear.text.trim(); ear.text = ''; clearTimeout(ear.timer)
  VP.last.print = ear.measure ? ear.measure() : null; ear.measure = null
  if (!t) return
  if (ear.waiter) { const w = ear.waiter; ear.waiter = null; w(t) } else ear.queue = [t] // only the latest unanswered utterance matters
}
function earRun() {
  if (!ear.on || !SR) return
  const r = new SR()
  r.lang = LANGS[ear.lang].stt; r.continuous = true; r.interimResults = true; r.maxAlternatives = 5
  ear.r = r; ear.base = 0
  r.onresult = (e: any) => { // eslint-disable-line @typescript-eslint/no-explicit-any
    const all = Array.from(e.results as Res)
    const res = all.slice(ear.base)
    const t = res.map((x) => x[0].transcript).join(' ').trim()
    if (!t) return
    if (ear.speaking) {
      const settled = res[res.length - 1].isFinal ? t : t.split(/\s+/).slice(0, -1).join(' ')
      if (settled.split(/\s+/).filter(Boolean).length < 2 || isEcho(settled, ear.speaking)) { // our own voice through the speaker
        if (res[res.length - 1].isFinal) ear.base = all.length
        return
      }
      stopSpeaking() // the user is talking: stop and listen
    }
    if (!ear.measure && VP.loadProfile()) ear.measure = VP.capture() // voice lock: measure this utterance
    const conf = res.filter((x) => x.isFinal && x[0].confidence > 0).map((x) => x[0].confidence)
    lastUnclear = conf.length > 0 && conf.reduce((a, b) => a + b, 0) / conf.length < MIN_CONFIDENCE
    lastAlternatives = [...new Set(Array.from({ length: 5 }, (_, k) => res.map((x) => (x[k] ?? x[0]).transcript).join(' ').trim()))]
    ear.text = t; ear.partial?.(t)
    clearTimeout(ear.timer)
    ear.timer = setTimeout(() => { ear.base = all.length; if (lastUnclear) { ear.text = ''; ear.waiter?.(''); ear.waiter = null; return } earDeliver() }, 2500) // 2.5 s of silence = end of sentence
  }
  r.onerror = (e: any) => { // eslint-disable-line @typescript-eslint/no-explicit-any
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') { ear.on = false; ear.fail?.(new Error('not-allowed')) }
  }
  const began = Date.now()
  r.onend = () => { if (ear.r === r) { if (ear.text) earDeliver(); setTimeout(earRun, Date.now() - began < 1000 ? 2000 : 150) } } // Chrome ends continuous sessions now and then: reopen (slowly if it keeps failing, e.g. offline)
  startOne(r, (err) => ear.fail?.(err))
}
// Chrome lets only one tab recognise speech at a time: a tab in the background gives the mic up, and takes it back when shown again
let earPaused = false
if (typeof document !== 'undefined') document.addEventListener('visibilitychange', () => {
  if (document.hidden && ear.on) { earPaused = true; ear.on = false; clearTimeout(ear.timer); const r = ear.r; ear.r = null; try { r?.abort() } catch { /* ended */ } }
  else if (!document.hidden && earPaused) { earPaused = false; ear.on = true; earRun() }
})

/** Open the always-on mic (no-op if already open). */
export function earOpen(lang: Lang) {
  if (ear.on && ear.lang === lang) return
  earClose(); ear.on = true; ear.lang = lang; ear.queue = []; earRun()
}
/** Close it (leaving the voice screen / stop). */
export function earClose() {
  ear.on = false; earPaused = false; clearTimeout(ear.timer); ear.text = ''; ear.queue = []
  const r = ear.r; ear.r = null; try { r?.abort() } catch { /* ended */ }
  if (ear.waiter) { const w = ear.waiter; ear.waiter = null; w('') }
}
/** Forget anything heard but not yet used (a new conversation). */
export const earFlush = () => { ear.queue = []; ear.text = ''; clearTimeout(ear.timer) }

/** Next thing the user says ('' if nobody speaks within silenceMs, or if Chrome was unsure). Rejects 'not-allowed' if the mic is denied. */
export function listen(lang: Lang, onPartial: (t: string) => void, handle: (l: Listener) => void, silenceMs = 0): Promise<string> {
  return new Promise((resolve, reject) => {
    lastUnclear = false
    earOpen(lang)
    ear.fail = reject
    ear.partial = onPartial
    let quiet: ReturnType<typeof setTimeout> | undefined
    const done = (t: string) => { clearTimeout(quiet); ear.partial = null; resolve(t) }
    if (ear.queue.length) return done(ear.queue.shift()!)
    ear.waiter = done
    if (silenceMs) quiet = setTimeout(() => { if (!ear.text && ear.waiter === done) { ear.waiter = null; done('') } }, silenceMs)
    handle({ stop: () => { if (ear.waiter === done) { if (ear.text) earDeliver(); else { ear.waiter = null; done('') } } }, // tap = "I'm done"
             cancel: () => { if (ear.waiter === done) { ear.waiter = null; done('') } } }) // stop waiting; whatever is said next goes to the next listener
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
