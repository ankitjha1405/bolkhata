// Chrome Web Speech API wrappers. Languages live here so new ones are one line each.
export const LANGS = {
  hi: { label: 'हिन्दी (Hindi)', stt: 'hi-IN', tts: 'hi-IN' },
  hinglish: { label: 'Hinglish', stt: 'en-IN', tts: 'hi-IN' },
} as const
export type Lang = keyof typeof LANGS

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
export const canListen = !!SR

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

export async function speak(text: string, lang: Lang): Promise<void> {
  const voices = await voicesReady
  return new Promise((done) => {
    if (!('speechSynthesis' in window)) return done()
    speechSynthesis.cancel()
    const u = new SpeechSynthesisUtterance(text)
    u.lang = LANGS[lang].tts
    const v = pickVoice(voices, u.lang)
    if (v) { u.voice = v; u.lang = v.lang }
    u.rate = 1
    u.onend = u.onerror = () => done()
    speechSynthesis.speak(u)
    setTimeout(done, 12000) // some Chrome builds never fire onend
  })
}

export type Listener = { stop: () => void }

/** Chrome's other guesses for the last thing heard (best first). The backend picks the one that names a real customer + amount. */
export let lastAlternatives: string[] = []

/** Listen once. onPartial gets live text; resolves with final text ('' if nothing heard). Rejects with 'not-allowed' if mic denied. */
export function listen(lang: Lang, onPartial: (t: string) => void, handle: (l: Listener) => void): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new SR()
    r.lang = LANGS[lang].stt
    r.interimResults = true
    r.maxAlternatives = 5
    let final = ''
    lastAlternatives = []
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onresult = (e: any) => {
      const res = Array.from(e.results as ArrayLike<ArrayLike<{ transcript: string }>>)
      const t = res.map((x) => x[0].transcript).join(' ')
      final = t
      // guess k = each segment's k-th alternative (falls back to its best)
      lastAlternatives = [...new Set(Array.from({ length: 5 }, (_, k) => res.map((x) => (x[k] ?? x[0]).transcript).join(' ').trim()))]
      onPartial(t)
    }
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onerror = (e: any) => (e.error === 'not-allowed' || e.error === 'service-not-allowed' ? reject(new Error('not-allowed')) : e.error === 'no-speech' ? resolve('') : reject(new Error(e.error)))
    r.onend = () => resolve(final.trim())
    r.start()
    handle({ stop: () => r.stop() })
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
    try { r.start() } catch { /* already started */ }
  }
  run()
  return { stop: () => { on = false; r?.stop() } }
}
