// Chrome Web Speech API wrappers. Languages live here so new ones are one line each.
export const LANGS = {
  hi: { label: 'हिन्दी (Hindi)', stt: 'hi-IN', tts: 'hi-IN' },
  hinglish: { label: 'Hinglish', stt: 'en-IN', tts: 'hi-IN' },
} as const
export type Lang = keyof typeof LANGS

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const SR: any = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
export const canListen = !!SR

export function speak(text: string, lang: Lang): Promise<void> {
  return new Promise((done) => {
    if (!('speechSynthesis' in window)) return done()
    speechSynthesis.cancel()
    const u = new SpeechSynthesisUtterance(text)
    u.lang = LANGS[lang].tts
    const v = speechSynthesis.getVoices().find((v) => v.lang === u.lang)
    if (v) u.voice = v
    u.rate = 0.95
    u.onend = u.onerror = () => done()
    speechSynthesis.speak(u)
    setTimeout(done, 12000) // some Chrome builds never fire onend
  })
}

export type Listener = { stop: () => void }

/** Listen once. onPartial gets live text; resolves with final text ('' if nothing heard). Rejects with 'not-allowed' if mic denied. */
export function listen(lang: Lang, onPartial: (t: string) => void, handle: (l: Listener) => void): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new SR()
    r.lang = LANGS[lang].stt
    r.interimResults = true
    r.maxAlternatives = 1
    let final = ''
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onresult = (e: any) => {
      const t = Array.from(e.results as ArrayLike<{ 0: { transcript: string } }>).map((x) => x[0].transcript).join(' ')
      final = t
      onPartial(t)
    }
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    r.onerror = (e: any) => (e.error === 'not-allowed' || e.error === 'service-not-allowed' ? reject(new Error('not-allowed')) : e.error === 'no-speech' ? resolve('') : reject(new Error(e.error)))
    r.onend = () => resolve(final.trim())
    r.start()
    handle({ stop: () => r.stop() })
  })
}
