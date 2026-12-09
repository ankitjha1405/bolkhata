import { useCallback, useEffect, useRef, useState } from 'react'
import { api, rs, when, type Customer, type Dashboard, type Note, type Preview, type Tx } from './api'
import { LANGS, canListen, lastAlternatives, lastUnclear, listen, speak, wake, type Lang, type Listener } from './voice'
import * as VP from './voiceprint'

type Page = 'talk' | 'overview' | 'customers' | 'transactions' | 'notes' | 'settings'
type Phase = 'idle' | 'speaking' | 'listening' | 'waiting' | 'thinking'
const SAMPLES = [
  'Ramesh ko 250 rupaye ka samaan udhaar diya',
  'Suresh ne 200 rupaye wapas diye',
  'Mohan ko 200, Suresh ne 500 diye aur Sunita ko dedh sau',
  'Priya ko 500 nahi nahi 300 udhaar',
  'Mohan ne 2 kilo cheeni aur ek Parle-G liya, 140',
  'Sunita ko yaad dilao',
  'aaj ka hisaab batao',
  '850 add karo uske account me',
  'Kal Mohan ko paise dene hain',
  'Aaj Amit ko Maggi nahi de paaya, kal yaad dilana',
  'Aaj jo uncle aaye the unka samaan nahi tha',
  'Aaj kuch yaad dilana tha?',
  'kal jo aaye the unko 200 udhaar',
  'jiska 500 baaki hai uska balance kitna hai',
  'dukaan band karo',
  'सुनीता को पांच सौ रुपये उधार दिए',
  'Mohan ka balance kitna hai',
  'Kamla ko 90 rupaye udhaar',
  'kul udhaar kitna hai',
]
let greeted = false // full greeting once per page load; after that just a short "Hmm?"
const NUDGE = 'Kya aap kuch entry karna chahte hain? Bataiye.'
const NOT_OWNER = 'Yeh awaaz maalik ki nahi lagti. Sirf maalik entry kar sakte hain.'
/** Voice lock: entry sentences (3+ words) must be measurable as the owner; short replies like "haan" just must not mismatch. */
const ownerSaid = (t: string) => VP.isOwner(t.trim().split(/\s+/).length >= 3)
const store = { get: (k: string) => { try { return localStorage.getItem(k) } catch { return null } }, set: (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } } }

const I = {
  talk: 'M12 15a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v7a3 3 0 0 0 3 3Zm6-3a6 6 0 0 1-12 0m6 6v3',
  overview: 'M3 12l9-8 9 8M5 10v10h5v-6h4v6h5V10',
  customers: 'M16 19v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1M9 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm13 9v-1a4 4 0 0 0-3-3.87M16 4.13a3 3 0 0 1 0 5.74',
  transactions: 'M4 6h16M4 12h16M4 18h10',
  notes: 'M9 11l3 3 8-8M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm7.4-3a7.4 7.4 0 0 0-.1-1.2l2-1.6-2-3.4-2.4 1a7 7 0 0 0-2-1.2L14.5 3h-4l-.4 2.6a7 7 0 0 0-2 1.2l-2.4-1-2 3.4 2 1.6a7.4 7.4 0 0 0 0 2.4l-2 1.6 2 3.4 2.4-1a7 7 0 0 0 2 1.2l.4 2.6h4l.4-2.6a7 7 0 0 0 2-1.2l2.4 1 2-3.4-2-1.6c.1-.4.1-.8.1-1.2Z',
  moon: 'M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z',
  up: 'M12 19V5m-6 6 6-6 6 6', down: 'M12 5v14m6-6-6 6-6-6', wallet: 'M3 7h15a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3V7Zm0 0 2-3h11M16 14h.01', users: 'M16 19v-1a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v1M9 10a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z',
}
const Icon = ({ d, className = 'size-5' }: { d: string; className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={d} /></svg>
)
const AV = ['bg-blue-100 text-blue-800', 'bg-indigo-100 text-indigo-800', 'bg-sky-100 text-sky-800', 'bg-cyan-100 text-cyan-800', 'bg-violet-100 text-violet-800']

export default function App() {
  const [page, setPage] = useState<Page>('overview')
  const [lang, setLang] = useState<Lang>((store.get('lang') as Lang) || 'hinglish')
  const [dash, setDash] = useState<Dashboard | null>(null)
  const [openCustomer, setOpenCustomer] = useState<number | null>(null)
  const [tick, setTick] = useState(0) // bump to refetch lists
  const [talkTick, setTalkTick] = useState(0) // bump = open Talk and start listening
  const [err, setErr] = useState('')
  const refresh = useCallback(() => { api.dashboard().then(setDash).catch((e) => setErr(e.message)); setTick((t) => t + 1) }, [])
  useEffect(refresh, [refresh])
  useEffect(() => store.set('lang', lang), [lang])

  const nav: [Page, string][] = [['talk', 'Talk'], ['overview', 'Overview'], ['customers', 'Customers'], ['transactions', 'Transactions'], ['notes', 'Yaad'], ['settings', 'Settings']]
  const go = (p: Page) => { setPage(p); setOpenCustomer(null) }
  const talk = () => { go('talk'); setTalkTick((t) => t + 1) }
  // mobile bar: Talk sits raised in the middle; Settings moves to the header gear
  const mobileNav: Page[] = ['overview', 'customers', 'talk', 'transactions', 'notes']
  return (
    <div className="min-h-screen md:flex">
      <aside className="hidden md:flex sticky top-0 h-screen w-64 shrink-0 flex-col gap-1 border-r border-blue-100 bg-white p-5 text-slate-500">
        <Logo />
        {nav.map(([p, l]) => (
          <button key={p} onClick={() => go(p)} className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-left text-[15px] font-medium transition ${page === p ? 'bg-brand-soft text-brand' : 'hover:bg-brand-soft/60 hover:text-brand'}`}>
            <Icon d={I[p]} />{l}
          </button>
        ))}
        <div className="mt-auto rounded-2xl bg-brand-soft p-3 text-xs leading-relaxed text-slate-600">🔒 Har entry aapki "haan" ke baad hi save hoti hai.</div>
      </aside>
      <main className="min-w-0 flex-1 px-4 pb-28 pt-4 md:px-8 md:pb-10 md:pt-8 max-w-6xl">
        <header className="mb-6 flex items-end justify-between gap-4">
          <div className="flex w-full items-center justify-between md:hidden"><Logo />
            <button onClick={() => go('settings')} aria-label="Settings" className={`mb-6 rounded-xl p-2 ${page === 'settings' ? 'bg-brand-soft text-brand' : 'text-slate-500'}`}><Icon d={I.settings} className="size-6" /></button></div>
          <div className="hidden md:block">
            <div className="text-sm text-slate-500">{new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long' })}</div>
            <h1 className="text-3xl font-bold tracking-tight">Namaste, Dukaandaar ji 🙏</h1>
          </div>
        </header>
        {err && <div className="mb-4 rounded-xl bg-red-50 p-3 text-red-800">Server se connect nahi ho paaya: {err}. Backend chal raha hai? <button className="underline" onClick={() => { setErr(''); refresh() }}>Retry</button></div>}
        {page === 'talk' && <Overview talkOnly talkTick={talkTick} dash={dash} lang={lang} onSaved={refresh} openCustomer={(id) => { setPage('customers'); setOpenCustomer(id) }} />}
        {page === 'overview' && <Overview dash={dash} lang={lang} onSaved={refresh} openCustomer={(id) => { setPage('customers'); setOpenCustomer(id) }} />}
        {page === 'customers' && (openCustomer
          ? <CustomerDetail id={openCustomer} tick={tick} back={() => setOpenCustomer(null)} />
          : <Customers tick={tick} open={setOpenCustomer} onCreated={refresh} />)}
        {page === 'transactions' && <Transactions tick={tick} />}
        {page === 'notes' && <Notes tick={tick} onChange={refresh} />}
        {page === 'settings' && <Settings lang={lang} setLang={setLang} />}
      </main>
      <nav className="md:hidden fixed bottom-0 inset-x-0 grid grid-cols-5 border-t border-blue-100 bg-white pb-[env(safe-area-inset-bottom)]">
        {mobileNav.map((p) => p === 'talk'
          ? <button key={p} onClick={talk} aria-label="Talk" className="-mt-7 flex flex-col items-center gap-0.5 text-xs font-semibold text-brand">
              <span className="grid size-16 place-items-center rounded-full bg-gradient-to-br from-[#8cc0ff] to-brand text-white shadow-lg shadow-blue-400/40 ring-4 ring-white"><Icon d={I.talk} className="size-7" /></span>Talk</button>
          : <button key={p} onClick={() => go(p)} className={`flex flex-col items-center gap-0.5 py-2 text-xs font-medium ${page === p ? 'text-brand' : 'text-slate-400'}`}><Icon d={I[p]} />{nav.find((n) => n[0] === p)![1]}</button>)}
      </nav>
      <button onClick={talk} aria-label="Talk to BolKhata" className="fixed bottom-8 right-8 z-20 hidden size-16 place-items-center rounded-full bg-gradient-to-br from-[#8cc0ff] to-brand text-white shadow-xl shadow-blue-400/40 transition hover:scale-105 md:grid">
        <Icon d={I.talk} className="size-7" /></button>
    </div>
  )
}

const Logo = () => (
  <div className="mb-6 flex items-center gap-2.5 px-1 text-2xl font-bold tracking-tight">
    <span className="grid size-9 place-items-center rounded-xl bg-gradient-to-br from-[#8cc0ff] to-brand text-white shadow-md"><Icon d="M12 15a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v7a3 3 0 0 0 3 3Zm6-3a6 6 0 0 1-12 0m6 6v3" /></span>
    <span>Bol<span className="text-brand">Khata</span></span>
  </div>
)

function Stat({ label, value, tone, icon }: { label: string; value: string; tone?: 'due' | 'got'; icon?: string }) {
  return (
    <div className="card p-4 md:p-5">
      <div className="flex items-center gap-2 text-sm text-slate-500">
        {icon && <span className={`grid size-8 place-items-center rounded-lg ${tone === 'due' ? 'bg-orange-50 text-due' : tone === 'got' ? 'bg-emerald-50 text-got' : 'bg-brand-soft text-brand'}`}><Icon d={icon} className="size-4" /></span>}
        {label}
      </div>
      <div className={`mt-1 text-2xl font-bold md:text-3xl ${tone === 'due' ? 'text-due' : tone === 'got' ? 'text-got' : ''}`}>{value}</div>
    </div>
  )
}

function TxRow({ t, showName = true }: { t: Tx; showName?: boolean }) {
  const credit = t.type === 'CREDIT'
  return (
    <li className="flex items-center justify-between gap-3 py-3">
      <div className="min-w-0">
        {showName && <div className="truncate font-semibold">{t.customer_name}</div>}
        <div className="truncate text-sm text-slate-500">{credit ? 'Udhaar diya' : 'Payment mila'}{t.description ? ` · ${t.description}` : ''} · {when(t.created_at)}</div>
      </div>
      <div className={`shrink-0 text-lg font-bold ${credit ? 'text-due' : 'text-got'}`}>{credit ? '+' : '−'}{rs(t.amount)}</div>
    </li>
  )
}

function Overview({ dash, lang, onSaved, openCustomer, talkOnly = false, talkTick = 0 }: { dash: Dashboard | null; lang: Lang; onSaved: () => void; openCustomer: (id: number) => void; talkOnly?: boolean; talkTick?: number }) {
  const [shopOpen, setShopOpen] = useState<boolean | null>(null)
  useEffect(() => { api.shop().then((r) => setShopOpen(r.open)).catch(() => {}) }, [])
  const [opening, setOpening] = useState(false)
  const closed = shopOpen === false
  const openShop = async () => {
    setOpening(true)
    try { const r = await api.shopAction('open'); setShopOpen(r.open); onSaved(); void speak(r.say, lang) } catch { /* stays closed; tap again */ }
    setOpening(false)
  }
  return (
    <div className="relative">
    {/* Night overlay: only "Open Dukaan" works while the shop is closed; fades to day on open */}
    <div aria-hidden={!closed} className={`night absolute -inset-3 z-10 flex items-start justify-center rounded-[2rem] pt-24 transition-opacity duration-1000 md:pt-40 ${closed ? 'opacity-100' : 'pointer-events-none opacity-0'}`}>
      <div className="flex flex-col items-center gap-4 px-6 text-center text-white">
        <span className="grid size-20 place-items-center rounded-full bg-white/15 shadow-[0_0_60px_10px_rgb(255_240_200/.25)]"><Icon d={I.moon} className="size-10 fill-amber-100 text-amber-100" /></span>
        <div><h2 className="text-2xl font-bold">Dukaan band hai</h2><p className="mt-1 text-white/75">Raat ho gayi. Subah dukaan kholiye, phir entry shuru.</p></div>
        <button disabled={opening || !closed} onClick={openShop} className="rounded-2xl bg-white px-7 py-3.5 text-lg font-semibold text-brand shadow-xl transition hover:scale-[1.03] disabled:opacity-60">
          {opening ? 'Khol rahi hoon…' : '☀️ Dukaan kholein'}
        </button>
      </div>
    </div>
    <div inert={closed} className={`space-y-6 transition duration-1000 ${closed ? 'opacity-40 saturate-50 blur-[1px]' : ''}`}>
      {!talkOnly && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat icon={I.up} label="Aaj ka udhaar" value={dash ? rs(dash.today_credit) : '…'} tone="due" />
        <Stat icon={I.down} label="Aaj mila" value={dash ? rs(dash.today_payments) : '…'} tone="got" />
        <Stat icon={I.wallet} label="Kul baaki udhaar" value={dash ? rs(dash.total_outstanding) : '…'} tone="due" />
        <Stat icon={I.users} label="Grahak" value={dash ? String(dash.customer_count) : '…'} />
      </div>}
      <Assistant lang={lang} onSaved={onSaved} openCustomer={openCustomer} shopOpen={shopOpen} setShopOpen={setShopOpen} startTick={closed ? 0 : talkTick} />
      {!talkOnly && <section className="card p-4 md:p-6">
        <h2 className="text-lg font-semibold">Recent activity</h2>
        <ul className="divide-y divide-black/5">{dash?.recent.map((t) => <TxRow key={t.id} t={t} />)}</ul>
      </section>}
    </div>
    </div>
  )
}

function Assistant({ lang, onSaved, openCustomer, shopOpen, setShopOpen, startTick = 0 }: { lang: Lang; onSaved: () => void; openCustomer: (id: number) => void; shopOpen: boolean | null; setShopOpen: (o: boolean) => void; startTick?: number }) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [bot, setBot] = useState('Mic dabaiye aur boliye — jaise "Ramesh ko 250 rupaye udhaar diya".')
  const [heard, setHeard] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [saved, setSaved] = useState<Customer | null>(null)
  const [micOk, setMicOk] = useState(canListen)
  const [typed, setTyped] = useState('')
  const [todo, setTodo] = useState<string[] | null>(null)
  const [link, setLink] = useState<{ href: string; label: string } | null>(null) // WhatsApp reminder / receipt
  const [handsFree, setHandsFree] = useState(store.get('handsFree') === '1')
  const [queue, setQueue] = useState<string[]>(() => { try { return JSON.parse(store.get('offlineQueue') || '[]') } catch { return [] } })
  useEffect(() => store.set('offlineQueue', JSON.stringify(queue)), [queue])
  useEffect(() => store.set('handsFree', handsFree ? '1' : '0'), [handsFree])
  const answer = useRef<((s: string) => void) | null>(null)
  const listener = useRef<Listener | null>(null)
  const session = useRef(0)

  const lastCustomer = useRef<number | undefined>(undefined) // for "uske / usko"
  const barged = useRef('') // what the user said while BolKhata was talking; becomes the next answer
  const say = async (text: string) => {
    setBot(text); setPhase('speaking')
    const t = await speak(text, lang, micOk ? (partial) => { setPhase('listening'); setHeard(partial) } : undefined)
    if (t) barged.current = t
  }

  const hear = useCallback((silenceMs = 0, onSilence?: () => void) => {
    setPhase('listening'); setHeard('')
    listen(lang, setHeard, (l) => (listener.current = l), silenceMs)
      .then(async (t) => {
        if (!t && lastUnclear) { setBot('Saaf sunai nahi diya, shor bahut hai. Dobara boliye.'); await speak('Saaf sunai nahi diya. Dobara boliye.', lang); return hear(silenceMs, onSilence) }
        if (!t) return onSilence ? onSilence() : setPhase('waiting')
        if (!ownerSaid(t)) { await speak(NOT_OWNER, lang); setBot(NOT_OWNER); return hear(silenceMs, onSilence) }
        answer.current?.(t)
      })
      .catch((e) => { if (e.message === 'not-allowed') setMicOk(false); setPhase('waiting') })
  }, [lang])

  /** Wait for the next user reply: voice, a button, or typing — whichever comes first.
   *  silenceMs: if nobody talks in time, run onSilence (e.g. a nudge) instead of just waiting. */
  const ask = (useMic = micOk, silenceMs = 0, onSilence?: () => void) => new Promise<string>((resolve) => {
    answer.current = (s) => { answer.current = null; listener.current?.stop(); setHeard(s); setPhase('thinking'); resolve(s) }
    if (barged.current) { // user already answered over us
      const b = barged.current; barged.current = ''
      if (ownerSaid(b)) return answer.current(b)
      setBot(NOT_OWNER); void speak(NOT_OWNER, lang).then(() => (useMic ? hear(silenceMs, onSilence) : setPhase('waiting'))); return
    }
    if (useMic) hear(silenceMs, onSilence); else setPhase('waiting')
  })

  const yesNo = async (id: number): Promise<boolean | null> => {
    for (let i = 0; i < 3; i++) {
      const a = await ask()
      if (session.current !== id) return null
      const r = (await api.yesno(a)).answer
      if (r) return r === 'yes'
      await say('Haan ya nahi boliye.')
    }
    return false
  }

  const handle = async (text: string, id: number, customerId?: number, item?: string): Promise<void> => {
    setHeard(text); setPhase('thinking'); setSaved(null); setLink(null); setTodo(null)
    let p: Preview
    try { p = await api.preview(text, customerId, lastAlternatives[0] === text ? lastAlternatives : [], lastCustomer.current, item) } catch (e) {
      if (!navigator.onLine || e instanceof TypeError) { // network down: keep the sentence, process when back online
        setQueue((q) => [...q, text]); await say('Internet nahi hai. Entry yaad rakh li, net aate hi karenge.'); setPhase('idle'); return
      }
      setBot(`Error: ${(e as Error).message}`); setPhase('idle'); return
    }
    if (session.current !== id) return
    text = p.heard; setHeard(text)
    if (p.todo) setTodo(p.todo)
    if (p.status === 'noted') onSaved()
    if (p.customer) lastCustomer.current = p.customer.id
    setPreview(p)
    if (p.say) await say(p.say)
    if (session.current !== id) return
    const requestId = crypto.randomUUID()
    switch (p.status) {
      case 'confirm':
      case 'new_customer': {
        const ok = await yesNo(id)
        if (ok === null) return
        if (!ok && p.status === 'new_customer') { // maybe the mic misheard an existing name: learn it ('remix' -> Ramesh)
          await say('Kis grahak ki entry thi? Naam boliye, ya cancel boliye.')
          const a = await ask()
          if (session.current !== id) return
          const found = (await api.yesno(a)).answer === 'no' ? undefined : (await api.customers(a))[0]
          if (found) { await api.alias(p.name!, found.id); return handle(text, id, found.id) }
        }
        if (!ok) { setPreview(null); await say('Theek hai, entry radd kar di.'); break }
        try {
          const r = await api.save({ customer_id: p.customer?.id, new_customer_name: p.customer ? undefined : p.name!, type: p.intent, amount: p.amount!, description: p.items || text, request_id: requestId })
          setPreview(null); setSaved(r.customer); onSaved()
          if (r.customer.phone) setLink({ href: r.receipt_link, label: `📲 ${r.customer.name} ko WhatsApp receipt bhejein` })
          await say(r.say)
        } catch (e) { await say(`Entry save nahi hui: ${(e as Error).message}`) }
        break
      }
      case 'multi': {
        const ok = await yesNo(id)
        if (ok === null) return
        if (!ok) { setPreview(null); await say('Theek hai, sab radd kar diya.'); break }
        try {
          for (const [i, e] of p.entries!.entries())
            await api.save({ customer_id: e.customer.id, type: e.intent, amount: e.amount, description: e.items || undefined, request_id: `${requestId}-${i}` })
          setPreview(null); onSaved()
          await say(`Ho gaya! ${p.entries!.length} entry save ho gayi.`)
        } catch (e) { await say(`Kuch entry save nahi hui: ${(e as Error).message}`) }
        break
      }
      case 'missing_item': { const a = await ask(); if (session.current === id) return handle(text, id, customerId, a); return }
      case 'missing_intent': { const a = await ask(); if (session.current === id) return handle(`${text} ${a}`, id, customerId); return }
      case 'shop': {
        try {
          const r = await api.shopAction(p.action!)
          setShopOpen(r.open); onSaved()
          await say(r.say)
        } catch (e) { await say(`Error: ${(e as Error).message}`) }
        break
      }
      case 'remind': setLink({ href: p.link!, label: `💬 ${p.customer!.name} ko WhatsApp reminder bhejein` }); break
      case 'ambiguous': {
        const a = await ask()
        if (session.current !== id) return
        const pick = a.startsWith('#') ? Number(a.slice(1)) : (await api.customers(a)).find((c) => p.matches!.some((m) => m.id === c.id))?.id
        if (pick) return handle(text, id, pick)
        await say('Grahak nahi mila. Entry radd kar di.'); setPreview(null)
        break
      }
      case 'missing_amount': { const a = await ask(); if (session.current === id) return handle(`${text} ${a}`, id, customerId) ; return }
      case 'missing_customer': { const a = await ask(); if (session.current === id) return handle(`${a} ko ${text}`, id) ; return }
      case 'unclear': case 'invalid_amount': { const a = await ask(); if (session.current === id) return handle(a, id) ; return }
      default: if (p.customer && p.status === 'answer') setSaved(p.customer)
    }
    if (session.current !== id) return
    if (barged.current) { const b = barged.current; barged.current = ''; if (ownerSaid(b)) return handle(b, id) }
    setPhase('idle')
  }

  const start = async (first?: string) => {
    const id = ++session.current
    setPreview(null); setSaved(null)
    if (first) return handle(first, id)
    await say(greeted ? 'Hmm?' : 'Namaste! Aaj kya entry karni hai?')
    greeted = true
    if (session.current !== id) return
    const t = await ask(micOk, 5000, async () => { // 5 s of silence: nudge once, then keep listening
      if (session.current !== id) return
      await say(NUDGE)
      if (session.current !== id || !answer.current) return
      if (barged.current) { const b = barged.current; barged.current = ''; answer.current(b) } else hear()
    })
    if (session.current === id) await handle(t, id)
  }

  const stop = () => { session.current++; answer.current = null; barged.current = ''; listener.current?.stop(); speechSynthesis.cancel(); setPreview(null); setPhase('idle'); setBot('Ruk gayi. Mic dabaiye aur dobara boliye.') }
  const reply = (s: string) => (answer.current ? answer.current(s) : start(s))
  const busy = phase !== 'idle'

  useEffect(() => { if (startTick && phase === 'idle') void start() }, [startTick]) // eslint-disable-line react-hooks/exhaustive-deps

  // Hands-free: while idle, say "Bol Khata" (optionally followed by the entry) to start
  useEffect(() => {
    if (!handsFree || !micOk || phase !== 'idle') return
    const w = wake(lang, (rest) => start(VP.loadProfile() ? undefined : rest || undefined)) // voice lock: re-ask so the entry gets measured
    return () => w.stop()
  }, [handsFree, micOk, phase, lang]) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <section className="hero relative overflow-hidden rounded-3xl p-5 text-white shadow-xl shadow-blue-400/30 md:p-8">
      {shopOpen !== null && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-2xl bg-white/10 px-4 py-2">
          <span className="font-medium">{shopOpen ? '🟢 Dukaan khuli hai' : '🔴 Dukaan band hai'}{VP.loadProfile() ? ' · 🔒 Voice lock on' : ''}</span>
          <button disabled={busy} onClick={() => start('kya bhool raha hoon')} className="rounded-xl bg-white/20 px-3 py-1.5 text-sm font-semibold disabled:opacity-50">🤔 Kya bhool raha hoon?</button>
          <button disabled={busy} onClick={() => start(shopOpen ? 'dukaan band karo' : 'dukaan kholo')}
            className="rounded-xl bg-white px-3 py-1.5 text-sm font-semibold text-brand disabled:opacity-50">
            {shopOpen ? 'Dukaan band karein + hisaab' : 'Dukaan kholein'}
          </button>
        </div>
      )}
      <div className="flex flex-col items-center gap-5 md:flex-row md:items-start md:gap-8">
        <button
          onClick={() => (phase === 'idle' ? start() : phase === 'waiting' && micOk ? hear() : phase === 'listening' ? listener.current?.stop() : stop())}
          aria-label={phase === 'listening' ? 'Stop listening' : 'Start voice entry'}
          className={`grid size-32 shrink-0 place-items-center rounded-full bg-white text-brand shadow-2xl ring-8 ring-white/15 transition active:scale-95 md:size-40 ${phase === 'listening' ? 'listening' : ''}`}>
          <svg viewBox="0 0 24 24" className="size-14 md:size-16" fill="currentColor" aria-hidden>
            {phase === 'idle' || phase === 'waiting' || phase === 'listening'
              ? <path d="M12 15a3 3 0 0 0 3-3V5a3 3 0 1 0-6 0v7a3 3 0 0 0 3 3Zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V22h2v-3.08A7 7 0 0 0 19 12h-2Z" />
              : <rect x="6" y="6" width="12" height="12" rx="2" />}
          </svg>
        </button>
        <div className="w-full min-w-0 flex-1 space-y-3">
          <div className="text-sm uppercase tracking-wide text-white/60">
            {{ idle: 'Tap to speak', speaking: 'BolKhata bol rahi hai…', listening: 'Sun rahi hoon…', waiting: micOk ? 'Mic dabaiye ya neeche chuniye' : 'Neeche chuniye ya likhiye', thinking: 'Samajh rahi hoon…' }[phase]}
          </div>
          <p className="text-xl font-semibold leading-snug md:text-2xl" aria-live="polite">{bot}</p>
          {micOk && (
            <label className="flex w-fit cursor-pointer items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-sm">
              <input type="checkbox" checked={handsFree} onChange={(e) => setHandsFree(e.target.checked)} className="accent-white" />
              🙌 Hands-free: bas boliye “Bol Khata…”{handsFree && phase === 'idle' ? ' (sun rahi hoon)' : ''}
            </label>
          )}
          {heard && <p className="rounded-xl bg-white/10 px-3 py-2 text-white/90">🗣️ “{heard}”</p>}

          {preview && ['confirm', 'new_customer'].includes(preview.status) && (
            <div className="rounded-2xl bg-white p-4 text-ink">
              {preview.duplicate && <div className="mb-2 rounded-lg bg-amber-100 px-3 py-1.5 text-sm text-amber-900">⚠️ Possible duplicate: same entry in the last few minutes</div>}
              {preview.risk && <div className="mb-2 rounded-lg bg-red-100 px-3 py-1.5 text-sm text-red-900">🚩 {preview.risk}</div>}
              {preview.status === 'new_customer' && <div className="mb-2 rounded-lg bg-brand-soft px-3 py-1.5 text-sm">✨ New customer will be created</div>}
              <dl className="grid grid-cols-3 gap-2 text-center">
                <div><dt className="text-xs text-slate-500">Grahak</dt><dd className="font-bold">{preview.customer?.name ?? preview.name}</dd></div>
                <div><dt className="text-xs text-slate-500">Rakam</dt><dd className="text-lg font-bold">{rs(preview.amount!)}</dd></div>
                <div><dt className="text-xs text-slate-500">Type</dt><dd className={`font-bold ${preview.intent === 'CREDIT' ? 'text-due' : 'text-got'}`}>{preview.intent === 'CREDIT' ? 'Udhaar' : 'Payment'}</dd></div>
              </dl>
              {preview.items && <p className="mt-2 text-center text-sm text-slate-600">🛒 {preview.items}</p>}
              {preview.customer && <p className="mt-2 text-center text-sm text-slate-600">Baaki: {rs(preview.customer.balance)} → <b>{rs(preview.new_balance!)}</b></p>}
              <div className="mt-3 grid grid-cols-2 gap-2">
                <button onClick={() => reply('haan')} className="rounded-xl bg-brand py-3 text-lg font-semibold text-white">✓ Haan, save</button>
                <button onClick={() => reply('nahi')} className="rounded-xl bg-black/5 py-3 text-lg font-semibold">✕ Nahi</button>
              </div>
            </div>
          )}
          {preview?.status === 'ambiguous' && (
            <div className="grid gap-2 sm:grid-cols-2">
              {preview.matches!.map((m) => (
                <button key={m.id} onClick={() => reply(`#${m.id}`)} className="rounded-xl bg-white px-4 py-3 text-left text-ink">
                  <div className="font-semibold">{m.name}</div><div className="text-sm text-slate-500">Baaki {rs(m.balance)}</div>
                </button>
              ))}
            </div>
          )}
          {preview?.status === 'multi' && (
            <div className="rounded-2xl bg-white p-4 text-ink">
              <ul className="divide-y divide-black/5">
                {preview.entries!.map((e, i) => (
                  <li key={i} className="flex items-center justify-between gap-3 py-2">
                    <div className="min-w-0"><div className="truncate font-semibold">{e.customer.name}</div>
                      <div className="text-sm text-slate-500">{e.intent === 'CREDIT' ? 'Udhaar' : 'Payment'}{e.items ? ` · ${e.items}` : ''} · baaki → {rs(e.new_balance)}</div></div>
                    <div className={`shrink-0 text-lg font-bold ${e.intent === 'CREDIT' ? 'text-due' : 'text-got'}`}>{e.intent === 'CREDIT' ? '+' : '−'}{rs(e.amount)}</div>
                  </li>
                ))}
              </ul>
              <div className="mt-3 grid grid-cols-2 gap-2">
                <button onClick={() => reply('haan')} className="rounded-xl bg-brand py-3 text-lg font-semibold text-white">✓ Sab save</button>
                <button onClick={() => reply('nahi')} className="rounded-xl bg-black/5 py-3 text-lg font-semibold">✕ Nahi</button>
              </div>
            </div>
          )}
          {todo && todo.length > 0 && (
            <ol className="list-decimal space-y-1 rounded-2xl bg-white p-4 pl-9 text-ink">{todo.map((x, i) => <li key={i}>{x}</li>)}</ol>
          )}
          {link && <a href={link.href} target="_blank" rel="noreferrer" className="block w-full rounded-2xl bg-[#25D366] px-4 py-3 text-center font-semibold text-white">{link.label}</a>}
          {queue.length > 0 && (
            <div className="rounded-2xl bg-white/15 p-3">
              <div className="mb-1 text-sm font-semibold">📴 Offline mein boli gayi entries ({queue.length})</div>
              {queue.map((q, i) => (
                <button key={i} disabled={busy} onClick={() => { setQueue((x) => x.filter((_, j) => j !== i)); start(q) }} className="mb-1 block w-full truncate rounded-lg bg-white/10 px-3 py-1.5 text-left text-sm hover:bg-white/20">▶ {q}</button>
              ))}
            </div>
          )}
          {saved && (
            <button onClick={() => openCustomer(saved.id)} className="w-full rounded-2xl bg-white/15 px-4 py-3 text-left hover:bg-white/25">
              ✅ <b>{saved.name}</b> — total baaki <b>{rs(saved.balance)}</b> · <span className="underline">Khata dekhein</span>
            </button>
          )}

          {!micOk && (
            <div className="rounded-xl bg-amber-50 p-3 text-sm text-amber-950">
              {canListen
                ? <>🎤 Microphone blocked. Chrome address bar mein 🔒 icon → <b>Microphone → Allow</b> karke page reload kariye. Tab tak neeche ke sample ya typing se demo chalaiye.</>
                : <>Yeh browser voice input support nahi karta. Chrome use kariye, ya neeche ke sample / typing se demo chalaiye.</>}
            </div>
          )}
          <form onSubmit={(e) => { e.preventDefault(); if (typed.trim()) { reply(typed.trim()); setTyped('') } }} className="flex gap-2">
            <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Ya yahan likhiye (correction / fallback)…" aria-label="Type a transaction"
              className="min-w-0 flex-1 rounded-xl bg-white/10 px-3 py-2 text-white placeholder:text-white/50 outline-none focus:bg-white/20" />
            <button className="rounded-xl bg-white/20 px-4 font-semibold">Bhejo</button>
          </form>
          {!busy && (
            <div>
              <div className="mb-1.5 text-xs uppercase tracking-wide text-white/50">Demo: try a sample sentence</div>
              <div className="flex flex-wrap gap-2">
                {SAMPLES.map((s) => <button key={s} onClick={() => start(s)} className="rounded-full bg-white/10 px-3 py-1.5 text-sm hover:bg-white/20">{s}</button>)}
              </div>
            </div>
          )}
        </div>
      </div>
    </section>
  )
}

function Customers({ tick, open, onCreated }: { tick: number; open: (id: number) => void; onCreated: () => void }) {
  const [q, setQ] = useState('')
  const [list, setList] = useState<Customer[]>([])
  const [adding, setAdding] = useState(false)
  useEffect(() => { const t = setTimeout(() => api.customers(q).then(setList), 200); return () => clearTimeout(t) }, [q, tick])
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">Customers</h1>
        <button onClick={() => setAdding(!adding)} className="rounded-xl bg-brand px-4 py-2 font-semibold text-white">+ Add</button>
      </div>
      {adding && <AddCustomer done={() => { setAdding(false); onCreated() }} />}
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="🔍 Search by name…" aria-label="Search customers" className="card w-full px-4 py-3 text-lg outline-none focus:ring-2 focus:ring-brand/30" />
      <ul className="card divide-y divide-slate-100 overflow-hidden">
        {list.map((c) => (
          <li key={c.id}>
            <button onClick={() => open(c.id)} className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-slate-50">
              <div className="flex min-w-0 items-center gap-3">
                <div className={`grid size-10 shrink-0 place-items-center rounded-full font-bold ${AV[c.id % AV.length]}`}>{c.name.split(' ').map((w) => w[0]).slice(0, 2).join('')}</div>
                <div className="min-w-0"><div className="truncate font-semibold">{c.name}</div><div className="text-sm text-slate-500">{c.last_activity ? when(c.last_activity) : 'No entries yet'}</div></div>
              </div>
              <div className={`text-lg font-bold ${c.balance > 0 ? 'text-due' : 'text-got'}`}>{rs(c.balance)}<div className="text-right text-xs font-normal text-slate-400">{c.balance > 0 ? 'baaki' : c.balance < 0 ? 'advance' : 'clear'}</div></div>
            </button>
          </li>
        ))}
        {!list.length && <li className="p-6 text-center text-slate-500">Koi grahak nahi mila</li>}
      </ul>
    </div>
  )
}

function AddCustomer({ done }: { done: () => void }) {
  const [f, setF] = useState({ name: '', phone: '', opening_balance: '' })
  const [err, setErr] = useState('')
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    api.createCustomer({ name: f.name, phone: f.phone || undefined, opening_balance: Number(f.opening_balance || 0) }).then(done).catch((e) => setErr(e.message))
  }
  const cls = 'rounded-xl border border-black/10 bg-white px-3 py-2 outline-none focus:border-brand'
  return (
    <form onSubmit={submit} className="grid gap-2 rounded-2xl bg-brand-soft p-4 sm:grid-cols-4">
      <input required className={cls} placeholder="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      <input className={cls} placeholder="Phone (optional)" inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
      <input className={cls} placeholder="Opening balance ₹" type="number" min="0" step="any" value={f.opening_balance} onChange={(e) => setF({ ...f, opening_balance: e.target.value })} />
      <button className="rounded-xl bg-brand py-2 font-semibold text-white">Save</button>
      {err && <p className="text-sm text-red-700 sm:col-span-4">{err}</p>}
    </form>
  )
}

function CustomerDetail({ id, tick, back }: { id: number; tick: number; back: () => void }) {
  const [c, setC] = useState<(Customer & { transactions: Tx[] }) | null>(null)
  const [remindLink, setRemindLink] = useState('')
  useEffect(() => { api.customer(id).then(setC); api.remind(id).then((r) => setRemindLink(r.link)).catch(() => {}) }, [id, tick])
  if (!c) return <p>Loading…</p>
  const credit = c.transactions.filter((t) => t.type === 'CREDIT').reduce((s, t) => s + t.amount, 0)
  const paid = c.transactions.filter((t) => t.type === 'PAYMENT').reduce((s, t) => s + t.amount, 0)
  return (
    <div className="space-y-4">
      <button onClick={back} className="text-brand font-medium">← All customers</button>
      <div><h1 className="text-2xl font-bold">{c.name}</h1>{c.phone && <p className="text-slate-500">📞 {c.phone}</p>}
        {c.balance > 0 && remindLink && <a href={remindLink} target="_blank" rel="noreferrer" className="mt-2 inline-block rounded-xl bg-[#25D366] px-4 py-2 font-semibold text-white">💬 WhatsApp reminder bhejein</a>}</div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Opening balance" value={rs(c.opening_balance)} />
        <Stat label="Udhaar diya" value={rs(credit)} tone="due" />
        <Stat label="Payment mila" value={rs(paid)} tone="got" />
        <Stat label="Outstanding" value={rs(c.balance)} tone={c.balance > 0 ? 'due' : 'got'} />
      </div>
      <section className="card p-4">
        <h2 className="font-semibold">Ledger</h2>
        <ul className="divide-y divide-black/5">{c.transactions.map((t) => <TxRow key={t.id} t={t} showName={false} />)}</ul>
        {!c.transactions.length && <p className="py-6 text-center text-slate-500">Abhi koi entry nahi</p>}
      </section>
    </div>
  )
}

function Transactions({ tick }: { tick: number }) {
  const [list, setList] = useState<Tx[]>([])
  useEffect(() => { api.transactions().then(setList) }, [tick])
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Transactions</h1>
      <ul className="card divide-y divide-slate-100 px-4">{list.map((t) => <TxRow key={t.id} t={t} />)}</ul>
    </div>
  )
}

function Settings({ lang, setLang }: { lang: Lang; setLang: (l: Lang) => void }) {
  return (
    <div className="max-w-lg space-y-4">
      <h1 className="text-2xl font-bold">Settings</h1>
      <fieldset className="space-y-2 card p-4">
        <legend className="px-1 font-semibold">Bhasha / Language</legend>
        {(Object.keys(LANGS) as Lang[]).map((k) => (
          <label key={k} className={`flex cursor-pointer items-center gap-3 rounded-xl p-3 ${lang === k ? 'bg-brand-soft' : ''}`}>
            <input type="radio" name="lang" checked={lang === k} onChange={() => setLang(k)} className="accent-brand size-5" />
            <span className="text-lg">{LANGS[k].label}</span>
          </label>
        ))}
        <p className="text-sm text-slate-500">Hindi listens in Devanagari (hi-IN); Hinglish listens as Indian English (en-IN). Replies are spoken in Hindi.</p>
      </fieldset>
      <VoiceLock lang={lang} />
    </div>
  )
}

const ENROLL_LINE = 'Main is dukaan ka maalik hoon, aur BolKhata mein sirf meri awaaz se entry hogi'

function VoiceLock({ lang }: { lang: Lang }) {
  const [prof, setProf] = useState(VP.loadProfile())
  const [prints, setPrints] = useState<VP.Print[]>([])
  const [rec, setRec] = useState(false)
  const [msg, setMsg] = useState('')
  /** Record one utterance and return its voiceprint. */
  const record = async () => {
    setRec(true); setMsg('Boliye…')
    const stop = VP.capture()
    try { await listen(lang, (t) => setMsg(`🗣️ ${t}`), () => {}) } catch { /* mic error */ }
    setRec(false)
    return stop()
  }
  const addSample = async () => {
    const p = await record()
    if (!p) return setMsg('Awaaz kam aayi. Thoda lamba aur saaf boliye.')
    const next = [...prints, p]
    setPrints(next)
    if (next.length >= 3) { const pr = VP.enroll(next); VP.saveProfile(pr); setProf(pr); setPrints([]); setMsg('✅ Voice lock on. Ab sirf aapki awaaz se entry hogi.') }
    else setMsg(`Sample ${next.length}/3 ho gaya. Ek baar aur.`)
  }
  const test = async () => {
    const p = await record()
    if (!p || !prof) return setMsg('Awaaz kam aayi, dobara boliye.')
    const sc = VP.score(p, prof)
    setMsg(sc <= prof.threshold ? `✅ Maalik ki awaaz (score ${sc.toFixed(2)} ≤ ${prof.threshold.toFixed(2)})` : `⛔ Doosri awaaz (score ${sc.toFixed(2)} > ${prof.threshold.toFixed(2)})`)
  }
  return (
    <section className="card space-y-3 p-4">
      <h2 className="font-semibold">🔒 Owner voice lock</h2>
      <p className="text-sm text-slate-600">Sirf maalik ki awaaz se entry. Teen baar yeh line boliye: <i>“{ENROLL_LINE}”</i></p>
      {!canListen && <p className="text-sm text-amber-700">Is browser mein mic nahi chalta. Chrome use kariye.</p>}
      <div className="flex flex-wrap gap-2">
        <button disabled={rec || !canListen} onClick={addSample} className="rounded-xl bg-brand px-4 py-2 font-semibold text-white disabled:opacity-50">
          {prof ? 'Dobara record karein' : `Sample record karein (${prints.length}/3)`}
        </button>
        {prof && <button disabled={rec} onClick={test} className="rounded-xl bg-black/5 px-4 py-2 font-semibold">Test my voice</button>}
        {prof && <button disabled={rec} onClick={() => { VP.saveProfile(null); setProf(null); setMsg('Voice lock band.') }} className="rounded-xl bg-black/5 px-4 py-2 font-semibold">Lock band karein</button>}
      </div>
      {msg && <p className="rounded-xl bg-brand-soft px-3 py-2 text-sm">{msg}</p>}
      <p className="text-xs text-slate-500">Sirf is phone/browser par save hota hai. Yeh halka check hai: shor mein kabhi galat mana kar sakta hai, aur recording se dhokha ho sakta hai. Screen ke buttons aur typing lock se bahar hain (phone maalik ke paas hai).</p>
    </section>
  )
}

function Notes({ tick, onChange }: { tick: number; onChange: () => void }) {
  const [d, setD] = useState<{ notes: Note[]; missed_report: string; forgot: string[] } | null>(null)
  const load = useCallback(() => { api.notes().then(setD) }, [])
  useEffect(load, [load, tick])
  if (!d) return <p>Loading…</p>
  const open = d.notes.filter((n) => !n.done)
  const day = (iso: string | null) => (iso ? new Date(iso + 'T00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' }) : 'Kabhi bhi')
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">Yaad 🧠</h1>
      <section className="card p-4">
        <h2 className="mb-2 font-semibold">🤔 Kya bhool raha hoon?</h2>
        {d.forgot.length ? <ol className="list-decimal space-y-1 pl-5">{d.forgot.map((x, i) => <li key={i}>{x}</li>)}</ol> : <p className="text-slate-500">Sab theek hai, kuch pending nahi.</p>}
      </section>
      <section className="card p-4">
        <h2 className="mb-1 font-semibold">📦 Maal khatam: kya maanga gaya</h2>
        <p className="text-slate-700">{d.missed_report}</p>
      </section>
      <section className="card p-4">
        <h2 className="font-semibold">Reminders ({open.length})</h2>
        <ul className="divide-y divide-black/5">
          {open.map((n) => (
            <li key={n.id} className="flex items-center justify-between gap-3 py-3">
              <div className="min-w-0">
                <div className="font-medium">{n.kind === 'missed' ? `📦 ${n.customer_name ?? 'Grahak'} ne ${n.item ?? 'maal'} maanga` : n.text}</div>
                <div className="text-sm text-slate-500">{day(n.due)}{n.customer_name && n.kind === 'todo' ? ` · ${n.customer_name}` : ''}</div>
              </div>
              <button onClick={() => api.noteDone(n.id).then(() => { load(); onChange() })} className="shrink-0 rounded-xl bg-brand-soft px-3 py-1.5 text-sm font-semibold text-brand">✓ Ho gaya</button>
            </li>
          ))}
        </ul>
        {!open.length && <p className="py-6 text-center text-slate-500">Koi reminder nahi. Boliye: “Kal Mohan ko paise dene hain”</p>}
      </section>
    </div>
  )
}
