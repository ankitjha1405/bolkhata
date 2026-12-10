import { useCallback, useEffect, useRef, useState } from 'react'
import { api, auth, rs, when, type Shop, type Customer, type Dashboard, type Note, type Preview, type Tx } from './api'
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
  'सुनीता को पांच सौ रुपये उधार दिए',
  'Mohan ka balance kitna hai',
  'kul udhaar kitna hai',
]
let greeted = false // full greeting once per page load; after that just a short "Hmm?"
const NUDGE = 'Kya aap kuch entry karna chahte hain? Bataiye.'
const NOT_OWNER = 'Yeh awaaz maalik ki nahi lagti. Sirf maalik entry kar sakte hain.'
/** Voice lock: entry sentences (3+ words) must be measurable as the owner; short replies like "haan" just must not mismatch. */
const ownerSaid = (t: string) => VP.isOwner(t.trim().split(/\s+/).length >= 3)
const store = { get: (k: string) => { try { return localStorage.getItem(k) } catch { return null } }, set: (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } } }

// lucide-style strokes, as in the design
const I: Record<string, string[]> = {
  talk: ['M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z', 'M19 10v2a7 7 0 0 1-14 0v-2', 'M12 19v3'],
  overview: ['M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8', 'M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
  customers: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'M9 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z', 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75'],
  transactions: ['M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z', 'M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8', 'M12 17.5v-11'],
  notes: ['M9 11l3 3 8-8', 'M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9'],
  settings: ['M12 3a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z', 'M20 21a8 8 0 0 0-16 0'],
  power: ['M12 2v10', 'M18.4 6.6a9 9 0 1 1-12.77.04'],
  search: ['M11 3a8 8 0 1 0 0 16 8 8 0 0 0 0-16Z', 'm21 21-4.3-4.3'],
}
const Icon = ({ n, className = 'size-[18px]' }: { n: string; className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth={2.25} strokeLinecap="round" strokeLinejoin="round" aria-hidden>{I[n].map((d) => <path key={d} d={d} />)}</svg>
)
const tagOf = (credit: boolean) => credit
  ? { tag: 'UDHAAR', cls: 'bg-due-soft text-due', text: 'text-due', sign: '+' }
  : { tag: 'JAMA', cls: 'bg-got-soft text-got', text: 'text-got', sign: '−' }
const initials = (n: string) => n.split(' ').map((w) => w[0]).slice(0, 2).join('').toUpperCase()
const time = (iso: string) => when(iso).split(', ').pop()!

const NAV: [Page, string, string][] = [['overview', 'Home', 'Aaj ki dukaan'], ['customers', 'Khata', 'Grahak'], ['talk', 'Bolo', 'Bolke entry'], ['transactions', 'Hisab', 'Saari entries'], ['settings', 'Profile', 'Settings']]

export default function App() {
  const [shop, setShop] = useState<Shop | null>(null)
  const [authed, setAuthed] = useState(!!auth.token())
  useEffect(() => { if (authed) api.me().then(setShop).catch(() => {}) }, [authed])
  const logout = () => { auth.set(null); setShop(null); setAuthed(false) }
  if (!authed) return <Login done={(t, s) => { auth.set(t); setShop(s); setAuthed(true) }} />
  return <Ledger shop={shop} logout={logout} />
}

function Login({ done }: { done: (token: string, shop: Shop) => void }) {
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [f, setF] = useState({ shop_name: '', owner: '', phone: '', pin: '', pin2: '', demo: false })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr('')
    if (mode === 'signup' && f.pin !== f.pin2) return setErr('Dono PIN ek jaise nahi hain.')
    setBusy(true)
    try {
      const r = mode === 'login' ? await api.login(f.phone, f.pin)
        : await api.signup({ shop_name: f.shop_name, owner: f.owner || undefined, phone: f.phone, pin: f.pin, demo: f.demo })
      done(r.token, r.shop)
    } catch (e) { setErr((e as Error).message) }
    setBusy(false)
  }
  const cls = 'h-12 w-full rounded-[10px] border border-line bg-white px-3 text-[16px] outline-none focus:border-navy'
  const pin = { inputMode: 'numeric' as const, pattern: '\\d{4,6}', minLength: 4, maxLength: 6, type: 'password', required: true, title: '4 se 6 ankon ka PIN' }
  return (
    <div className="grid min-h-screen place-items-center px-4 py-10">
      <form onSubmit={submit} className="card flex w-full max-w-[400px] flex-col gap-3 p-6">
        <Logo className="mb-2 text-3xl" />
        <h1 className="font-display text-[24px] font-extrabold text-navy">{mode === 'login' ? 'Login karein' : 'Naya khata banaiye'}</h1>
        {mode === 'signup' && <>
          <label className="grid gap-1 text-sm text-muted">Dukaan ka naam<input required maxLength={80} className={cls} value={f.shop_name} onChange={set('shop_name')} autoComplete="organization" /></label>
          <label className="grid gap-1 text-sm text-muted">Aapka naam (optional)<input maxLength={80} className={cls} value={f.owner} onChange={set('owner')} autoComplete="name" /></label>
        </>}
        <label className="grid gap-1 text-sm text-muted">Mobile number<input required inputMode="tel" autoComplete="tel" className={cls} placeholder="98765 43210" value={f.phone} onChange={set('phone')} /></label>
        <label className="grid gap-1 text-sm text-muted">PIN (4–6 ank)<input {...pin} className={cls} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={f.pin} onChange={set('pin')} /></label>
        {mode === 'signup' && <>
          <label className="grid gap-1 text-sm text-muted">PIN dobara<input {...pin} className={cls} autoComplete="new-password" value={f.pin2} onChange={set('pin2')} /></label>
          <label className="flex items-center gap-2 text-sm text-muted"><input type="checkbox" checked={f.demo} onChange={set('demo')} className="size-4" />Sample grahak daal do (try karne ke liye)</label>
        </>}
        {err && <p role="alert" className="text-sm text-due">{err}</p>}
        <button disabled={busy} className="btn-red h-12">{busy ? 'Ruko…' : mode === 'login' ? 'Login' : 'Khata banao'}</button>
        <button type="button" onClick={() => { setMode(mode === 'login' ? 'signup' : 'login'); setErr('') }} className="text-sm font-semibold text-navy underline">
          {mode === 'login' ? 'Naya khata banaiye' : 'Pehle se khata hai? Login'}</button>
      </form>
    </div>
  )
}

function Ledger({ shop: me, logout }: { shop: Shop | null; logout: () => void }) {
  const [page, setPage] = useState<Page>('overview')
  const [lang, setLang] = useState<Lang>((store.get('lang') as Lang) || 'hinglish')
  const [dash, setDash] = useState<Dashboard | null>(null)
  const [openCustomer, setOpenCustomer] = useState<number | null>(null)
  const [tick, setTick] = useState(0) // bump to refetch lists
  const [talkTick, setTalkTick] = useState(0) // bump = open Bolo and start listening
  const [err, setErr] = useState('')
  const [shopOpen, setShopOpen] = useState<boolean | null>(null)
  const [shopBusy, setShopBusy] = useState(false)
  const refresh = useCallback(() => { api.dashboard().then(setDash).catch((e) => setErr(e.message)); setTick((t) => t + 1) }, [])
  useEffect(refresh, [refresh])
  useEffect(() => { api.shop().then((r) => setShopOpen(r.open)).catch(() => {}) }, [])
  useEffect(() => store.set('lang', lang), [lang])

  const go = (p: Page) => { setPage(p); setOpenCustomer(null) }
  const talk = () => { go('talk'); setTalkTick((t) => t + 1) }
  const shop = async (action: 'open' | 'close') => {
    setShopBusy(true)
    try { const r = await api.shopAction(action); setShopOpen(r.open); refresh(); void speak(r.say, lang) } catch (e) { setErr((e as Error).message) }
    setShopBusy(false)
  }
  const closed = shopOpen === false
  const [, title, eyebrow] = NAV.find((n) => n[0] === page)!
  const today = new Date().toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }).toUpperCase()
  const openCust = (id: number) => { setPage('customers'); setOpenCustomer(id) }

  return (
    <div className="relative min-h-screen md:grid md:grid-cols-[240px_minmax(0,1fr)]">
      <aside className="sticky top-0 hidden h-screen flex-col gap-6 border-r border-line px-4 py-6 md:flex">
        <Logo className="px-2 py-1 text-2xl" />
        <nav className="flex flex-col gap-1">
          {NAV.filter(([p]) => p !== 'talk').map(([p, l]) => (
            <button key={p} onClick={() => go(p)} aria-current={page === p ? 'page' : undefined}
              className={`flex h-11 items-center gap-3 rounded-xl px-3 font-display text-[15px] font-semibold ${page === p ? 'bg-navy text-white' : 'text-navy hover:bg-mist'}`}>
              <Icon n={p} />{l}
            </button>
          ))}
        </nav>
        <ShopCard open={shopOpen} busy={shopBusy} onClose={() => shop('close')} className="mt-auto" />
      </aside>

      <main className="flex min-h-screen min-w-0 flex-col">
        {/* mobile top bar */}
        <div className="flex items-center justify-between gap-3 border-b border-line px-4 pb-3 pt-3 md:hidden">
          <Logo className="text-[22px]" />
          {shopOpen && <button disabled={shopBusy} onClick={() => shop('close')} className="flex h-12 items-center gap-1.5 rounded-xl border-2 border-navy px-3 font-display text-[13px] font-bold text-navy">
            <span className="size-2 rounded-full bg-got" />Band karo</button>}
        </div>
        <header className="flex items-center justify-between gap-6 border-b border-line px-4 py-4 md:px-8 md:py-6">
          <div className="min-w-0 flex-1">
            <div className="eyebrow">{eyebrow}</div>
            <h1 className="font-display text-[26px] font-extrabold leading-tight tracking-[-0.025em] text-navy md:text-[40px]">{title}</h1>
          </div>
          <div className="hidden flex-none items-center gap-3 md:flex">
            <div className="whitespace-nowrap rounded bg-mist px-2 py-1.5 font-display text-xs font-extrabold tracking-[0.1em] text-navy">{today}</div>
          </div>
        </header>
        <div className="flex-1 px-4 pb-28 pt-6 md:p-8">
          {err && <div className="mb-4 rounded-xl border border-due bg-due-soft p-3 text-ink">Server se connect nahi ho paaya: {err}. Backend chal raha hai? <button className="font-semibold underline" onClick={() => { setErr(''); refresh() }}>Retry</button></div>}
          {page === 'talk' && <Assistant lang={lang} onSaved={refresh} openCustomer={openCust} shopOpen={shopOpen} setShopOpen={setShopOpen} startTick={closed ? 0 : talkTick} />}
          {page === 'overview' && <div className="flex flex-col gap-8"><Overview dash={dash} seeAll={() => go('transactions')} /><Notes tick={tick} onChange={refresh} /></div>}
          {page === 'customers' && (openCustomer
            ? <CustomerDetail id={openCustomer} tick={tick} back={() => setOpenCustomer(null)} />
            : <Customers tick={tick} open={setOpenCustomer} onCreated={refresh} total={dash?.total_outstanding} />)}
          {page === 'transactions' && <Transactions tick={tick} />}
          {page === 'settings' && <Settings me={me} logout={logout} lang={lang} setLang={setLang} shopOpen={shopOpen} busy={shopBusy} onClose={() => shop('close')} />}
        </div>
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-10 grid grid-cols-5 border-t border-line bg-paper pb-[env(safe-area-inset-bottom)] md:hidden">
        {NAV.map(([p, l]) => (
          <button key={p} onClick={() => (p === 'talk' ? talk() : go(p))} className={`flex flex-col items-center gap-0.5 py-2 font-display text-[11px] font-bold ${page === p ? 'text-due' : 'text-muted'}`}>
            <Icon n={p} className="size-5" />{l}
          </button>
        ))}
      </nav>

      {/* web: Bolo lives in a floating mic button */}
      {page !== 'talk' && <button onClick={talk} aria-label="Bolo: voice entry" className="fixed bottom-8 right-8 z-20 hidden size-16 place-items-center rounded-full bg-due text-white shadow-[0_6px_16px_rgba(32,44,67,0.3)] transition hover:scale-105 hover:bg-due-dark md:grid"><Icon n="talk" className="size-7" /></button>}

      {/* Closed shop = rolling shutter: rolls down on close, rolls up (bottom to top) on open */}
      <div aria-hidden={!closed} inert={!closed}
        className={`shutter fixed inset-0 z-30 flex flex-col px-6 py-8 text-white transition-transform duration-[1400ms] ease-[cubic-bezier(0.65,0,0.35,1)] md:px-12 ${closed ? 'translate-y-0' : 'pointer-events-none -translate-y-full'}`}>
        <span className="shutter-bar" aria-hidden />
        <Logo className="text-2xl" light />
        <div className="flex max-w-[760px] flex-1 flex-col items-start justify-center gap-6 self-start rounded-xl bg-navy/90 p-6 md:my-auto md:max-h-fit md:p-10">
          <div className="rounded bg-gold px-2.5 py-1.5 font-display text-[13px] font-extrabold tracking-[0.12em] text-navy">BAND</div>
          <h2 className="font-display text-6xl font-black leading-[0.92] tracking-[-0.05em] md:text-[104px]">Dukaan band hai.</h2>
          <p className="text-[19px] leading-relaxed text-mist">Shutter uthaiye. Aapka khata taiyaar hai.</p>
          <button disabled={shopBusy || !closed} onClick={() => shop('open')} className="btn-red mt-2 h-14 px-8 text-lg"><Icon n="power" className="size-5" />{shopBusy ? 'Khol rahi hoon…' : 'Dukaan kholo'}</button>
        </div>
      </div>
    </div>
  )
}

const Logo = ({ className = '', light = false }: { className?: string; light?: boolean }) => (
  <div className={`font-display font-black leading-none tracking-[-0.055em] ${light ? 'text-white' : 'text-navy'} ${className}`}>BolKhata<span className={light ? 'text-gold' : 'text-due'}>.</span></div>
)

function ShopCard({ open, busy, onClose, className = '' }: { open: boolean | null; busy: boolean; onClose: () => void; className?: string }) {
  return (
    <div className={`card flex flex-col gap-3 p-4 ${className}`}>
      <div className="flex flex-col gap-1">
        <div className="eyebrow tracking-[0.12em]">Meri dukaan</div>
        <div className={`flex items-center gap-1.5 text-sm font-medium ${open ? 'text-got' : 'text-muted'}`}><span className={`size-2 rounded-full ${open ? 'bg-got' : 'bg-muted'}`} />{open ? 'Khuli hai' : open === false ? 'Band hai' : '…'}</div>
      </div>
      {open && <button disabled={busy} onClick={onClose} className="btn-line whitespace-nowrap px-3 text-sm"><Icon n="power" className="size-4" />Dukaan band karo</button>}
      {VP.loadProfile() && <div className="text-xs text-muted">🔒 Voice lock on</div>}
    </div>
  )
}

function Stat({ label, value, sub, kind }: { label: string; value: string; sub?: string; kind?: 'due' | 'got' | 'gold' | 'navy' }) {
  if (kind === 'navy') return (
    <div className="flex flex-col gap-2 rounded-xl bg-navy p-3.5 text-white md:gap-4 md:p-6">
      <div className="eyebrow tracking-[0.12em] !text-mist">{label}</div>
      <div className="font-display text-[40px] font-black leading-[0.9] tracking-[-0.05em] md:text-[56px]">{value}</div>
      {sub && <div className="text-sm font-medium text-mist">{sub}</div>}
    </div>
  )
  return (
    <div className="card flex flex-col items-start gap-2.5 p-3.5 md:gap-4 md:p-6">
      <div className="eyebrow tracking-[0.12em]">{label}</div>
      {kind === 'gold'
        ? <div className="-rotate-[4deg] rounded-full border-2 border-navy bg-gold px-3 py-1.5 font-mono text-xl font-bold leading-none text-navy shadow-[2px_2px_0_#202C43] md:px-4 md:py-2 md:text-[30px]">{value}</div>
        : <div className={`font-mono text-2xl font-bold leading-none tracking-[-0.02em] md:text-4xl ${kind === 'due' ? 'text-due' : kind === 'got' ? 'text-got' : 'text-navy'}`}>{value}</div>}
      {sub && <div className="text-sm font-medium text-muted">{sub}</div>}
    </div>
  )
}

/** One ledger row: table on desktop, two-line card row on phone. */
function TxRow({ t, showName = true, clock = false }: { t: Tx; showName?: boolean; clock?: boolean }) {
  const g = tagOf(t.type === 'CREDIT')
  const note = t.description || (t.type === 'CREDIT' ? 'Udhaar diya' : 'Payment mila')
  const at = clock ? time(t.created_at) : when(t.created_at)
  return (
    <li className="grid min-h-16 grid-cols-[minmax(0,1fr)_auto] items-center gap-3 border-b border-line py-2 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_130px_90px_140px] md:gap-4">
      <div className="min-w-0">
        <div className="truncate text-base font-semibold md:text-[17px]">{showName ? t.customer_name : note}</div>
        <div className="truncate text-[13px] text-muted md:hidden">{showName ? `${note} · ` : ''}<span className="font-mono">{at}</span></div>
      </div>
      <div className="hidden truncate text-muted md:block">{showName ? note : ''}</div>
      <div className="hidden font-mono text-sm font-medium text-muted md:block">{at}</div>
      <div className="hidden md:block"><span className={`tag ${g.cls}`}>{g.tag}</span></div>
      <div className="flex flex-col items-end gap-1">
        <div className={`font-mono text-base font-semibold md:text-[17px] ${g.text}`}>{g.sign}{rs(t.amount)}</div>
        <span className={`tag px-1.5 py-0.5 text-[10px] md:hidden ${g.cls}`}>{g.tag}</span>
      </div>
    </li>
  )
}

const SectionHead = ({ title, action }: { title: string; action?: React.ReactNode }) => (
  <div className="flex items-center justify-between border-b-2 border-ink pb-2.5">
    <h2 className="font-display text-[19px] font-bold tracking-[-0.02em] text-navy md:text-[26px]">{title}</h2>{action}
  </div>
)

function Overview({ dash, seeAll }: { dash: Dashboard | null; seeAll: () => void }) {
  const v = (n?: number) => (dash ? rs(n!) : '…')
  return (
    <div className="flex flex-col gap-6 md:gap-8">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-6">
        <Stat label="Aaj ka udhaar" value={v(dash?.today_credit)} sub="Udhaar diya" kind="due" />
        <Stat label="Aaj mila" value={v(dash?.today_payments)} sub="Jama hua" kind="got" />
        <Stat label="Kul baaki udhaar" value={v(dash?.total_outstanding)} sub="Grahakon se lena hai" kind="gold" />
        <Stat label="Grahak" value={dash ? String(dash.customer_count) : '…'} sub="Khate mein" kind="navy" />
      </div>
      <section>
        <SectionHead title="Recent transactions" action={<button onClick={seeAll} className="h-10 font-display text-[15px] font-bold text-navy underline">Sab dekho</button>} />
        <ul>{dash?.recent.map((t) => <TxRow key={t.id} t={t} />)}</ul>
        {dash && !dash.recent.length && <p className="py-8 text-center text-muted">Abhi koi entry nahi. Bolo dabaiye aur shuru kariye.</p>}
      </section>
    </div>
  )
}

function Assistant({ lang, onSaved, openCustomer, shopOpen, setShopOpen, startTick = 0 }: { lang: Lang; onSaved: () => void; openCustomer: (id: number) => void; shopOpen: boolean | null; setShopOpen: (o: boolean) => void; startTick?: number }) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [bot, setBot] = useState('')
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
          if (r.customer.phone) setLink({ href: r.receipt_link, label: `${r.customer.name} ko WhatsApp receipt bhejo` })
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
      case 'remind': setLink({ href: p.link!, label: `${p.customer!.name} ko WhatsApp reminder bhejo` }); break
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

  const confirming = preview && ['confirm', 'new_customer'].includes(preview.status)
  const label = { idle: 'Dabao aur bolo', speaking: 'BolKhata bol rahi hai…', listening: 'Sun rahi hoon…', waiting: micOk ? 'Mic dabaiye ya neeche chuniye' : 'Neeche chuniye ya likhiye', thinking: 'Samajh rahi hoon…' }[phase]
  const g = preview?.intent ? tagOf(preview.intent === 'CREDIT') : null
  return (
    <div className="mx-auto flex max-w-[640px] flex-col items-center gap-6 text-center md:pt-4">
      {!confirming && <>
        <div className="flex flex-col items-center gap-3">
          <div className="hidden font-display text-[44px] font-extrabold leading-[1.12] tracking-[-0.03em] text-navy [text-wrap:balance] md:block">Aap bolo, khata likhega.</div>
          <p className="max-w-[460px] text-base leading-relaxed text-muted md:text-[17px]">Rakam, grahak ka naam, aur udhaar ya jama. Hindi ya Hinglish, jaise aap bolte ho.</p>
        </div>
        <button
          onClick={() => (phase === 'idle' ? start() : phase === 'waiting' && micOk ? hear() : phase === 'listening' ? listener.current?.stop() : stop())}
          aria-label={phase === 'listening' ? 'Stop listening' : 'Start voice entry'}
          className={`relative grid size-32 place-items-center rounded-full text-white shadow-[0_6px_16px_rgba(32,44,67,0.22)] transition-colors duration-200 md:size-[136px] ${phase === 'listening' ? 'bg-navy' : 'bg-due hover:bg-due-dark'}`}>
          {phase === 'listening' && <><span className="ring-pulse absolute inset-0 rounded-full border-2 border-navy" /><span className="ring-pulse absolute inset-0 rounded-full border-2 border-navy [animation-delay:.7s]" /></>}
          {phase === 'speaking' || phase === 'thinking'
            ? <svg viewBox="0 0 24 24" className="relative size-11 md:size-12" fill="currentColor" aria-hidden><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
            : <Icon n="talk" className="relative size-11 md:size-12" />}
        </button>
        <div className="text-[15px] font-medium text-muted">{label}</div>
        {bot && <p className="font-display text-xl font-bold leading-snug text-navy md:text-2xl" aria-live="polite">{bot}</p>}
        {heard && <p className="max-w-[540px] text-xl font-medium leading-snug text-muted md:text-2xl">“{heard}”</p>}
      </>}

      {confirming && g && (
        <div className="flex w-full max-w-[520px] flex-col gap-5 text-left">
          <div className="flex flex-col gap-1.5"><div className="eyebrow">Aapne kaha</div><div className="text-lg font-medium leading-snug md:text-[22px]">“{heard}”</div></div>
          {bot && <p className="font-display text-lg font-bold text-navy" aria-live="polite">{bot}</p>}
          <div className="card flex flex-col gap-4 p-4 md:p-6">
            {preview.duplicate && <div className="rounded bg-gold/30 px-3 py-1.5 text-sm text-navy">⚠️ Shayad duplicate: yahi entry abhi kuch minute pehle bhi hui</div>}
            {preview.risk && <div className="rounded bg-due-soft px-3 py-1.5 text-sm text-due">🚩 {preview.risk}</div>}
            <div className="flex items-center justify-between gap-3">
              <span className={`tag ${g.cls}`}>{g.tag}</span>
              <span className="font-mono text-sm font-medium text-muted">Aaj · abhi</span>
            </div>
            <div className={`font-mono text-[44px] font-bold leading-none tracking-[-0.02em] md:text-[56px] ${g.text}`}>{g.sign}{rs(preview.amount!)}</div>
            <dl className="flex flex-col border-t-2 border-ink">
              <div className="flex justify-between border-b border-line py-3"><dt className="text-muted">Grahak</dt><dd className="font-semibold">{preview.customer?.name ?? preview.name}{preview.status === 'new_customer' && <span className="tag ml-2 bg-mist text-navy">NAYA</span>}</dd></div>
              {preview.customer && <div className="flex justify-between border-b border-line py-3"><dt className="text-muted">Baaki</dt><dd className="font-mono">{rs(preview.customer.balance)} → <b>{rs(preview.new_balance!)}</b></dd></div>}
              <div className="flex justify-between pt-3"><dt className="text-muted">Note</dt><dd>{preview.items || '—'}</dd></div>
            </dl>
          </div>
          <div className="flex flex-col-reverse gap-3 md:flex-row">
            <button onClick={() => reply('nahi')} className="btn-line h-[52px] md:h-11">Dobara bolo</button>
            <button onClick={() => reply('haan')} className="btn-red h-[52px] flex-1 md:h-11">Haan, save karo</button>
          </div>
        </div>
      )}

      {preview?.status === 'ambiguous' && (
        <div className="grid w-full gap-2 sm:grid-cols-2">
          {preview.matches!.map((m) => (
            <button key={m.id} onClick={() => reply(`#${m.id}`)} className="card flex items-center gap-3 px-4 py-3 text-left hover:bg-mist">
              <span className="grid size-10 place-items-center rounded-full bg-mist font-display text-sm font-extrabold text-navy">{initials(m.name)}</span>
              <span><span className="block font-semibold">{m.name}</span><span className="font-mono text-sm text-muted">Baaki {rs(m.balance)}</span></span>
            </button>
          ))}
        </div>
      )}
      {preview?.status === 'multi' && (
        <div className="card w-full p-4 text-left">
          <ul>{preview.entries!.map((e, i) => { const t = tagOf(e.intent === 'CREDIT'); return (
            <li key={i} className="flex items-center justify-between gap-3 border-b border-line py-3 last:border-0">
              <div className="min-w-0"><div className="truncate font-semibold">{e.customer.name}</div>
                <div className="text-sm text-muted">{e.items ? `${e.items} · ` : ''}baaki → <span className="font-mono">{rs(e.new_balance)}</span></div></div>
              <div className="flex flex-col items-end gap-1"><span className={`font-mono font-semibold ${t.text}`}>{t.sign}{rs(e.amount)}</span><span className={`tag text-[10px] ${t.cls}`}>{t.tag}</span></div>
            </li>) })}</ul>
          <div className="mt-4 flex gap-3">
            <button onClick={() => reply('nahi')} className="btn-line">Nahi</button>
            <button onClick={() => reply('haan')} className="btn-red flex-1">Haan, sab save karo</button>
          </div>
        </div>
      )}
      {todo && todo.length > 0 && (
        <ol className="card w-full list-decimal space-y-1 p-4 pl-9 text-left">{todo.map((x, i) => <li key={i}>{x}</li>)}</ol>
      )}
      {link && <a href={link.href} target="_blank" rel="noreferrer" className="flex h-12 w-full items-center justify-center rounded-xl bg-got font-display font-bold text-white no-underline">💬 {link.label}</a>}
      {saved && (
        <button onClick={() => openCustomer(saved.id)} className="card flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-mist">
          <span><b>{saved.name}</b> · total baaki <span className="font-mono font-semibold text-due">{rs(saved.balance)}</span></span>
          <span className="font-display font-bold text-navy underline">Khata dekho</span>
        </button>
      )}
      {queue.length > 0 && (
        <div className="card w-full p-3 text-left">
          <div className="eyebrow mb-2">Offline mein boli gayi entries ({queue.length})</div>
          {queue.map((q, i) => (
            <button key={i} disabled={busy} onClick={() => { setQueue((x) => x.filter((_, j) => j !== i)); start(q) }} className="mb-1 block w-full truncate rounded-lg border border-line px-3 py-2 text-left text-sm hover:bg-mist">▶ {q}</button>
          ))}
        </div>
      )}
      {!micOk && (
        <div className="w-full rounded-xl border border-gold bg-gold/15 p-3 text-left text-sm">
          {canListen
            ? <>🎤 Microphone blocked. Chrome address bar mein 🔒 icon → <b>Microphone → Allow</b> karke page reload kariye. Tab tak neeche ke sample ya typing se chalaiye.</>
            : <>Yeh browser voice input support nahi karta. Chrome use kariye, ya neeche ke sample / typing se chalaiye.</>}
        </div>
      )}

      <div className="flex w-full flex-wrap items-center justify-center gap-2">
        {shopOpen && <button disabled={busy} onClick={() => start('kya bhool raha hoon')} className="chip border-navy text-navy hover:bg-mist disabled:opacity-50">🤔 Kya bhool raha hoon?</button>}
        {micOk && <label className="chip flex cursor-pointer items-center gap-2 border-line bg-white text-navy">
          <input type="checkbox" checked={handsFree} onChange={(e) => setHandsFree(e.target.checked)} className="size-4 accent-[#202C43]" />
          Hands-free “Bol Khata”{handsFree && phase === 'idle' ? ' · sun rahi hoon' : ''}
        </label>}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); if (typed.trim()) { reply(typed.trim()); setTyped('') } }} className="flex h-12 w-full items-center gap-2 rounded-[10px] border border-line bg-white pl-3.5 pr-1.5">
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder="Ya yahan likhiye…" aria-label="Type a transaction" className="min-w-0 flex-1 bg-transparent outline-none" />
        <button className="h-9 rounded-lg bg-navy px-4 font-display text-sm font-bold text-white">Bhejo</button>
      </form>
      {!busy && !confirming && (
        <div className="flex w-full flex-col items-center gap-3">
          <div className="eyebrow">Aise bolke dekho</div>
          <div className="flex flex-col items-stretch gap-2 self-stretch md:flex-row md:flex-wrap md:justify-center md:self-auto">
            {SAMPLES.map((s) => <button key={s} onClick={() => start(s)} className="min-h-11 rounded-xl border border-line bg-white px-4 py-2 text-left text-[15px] hover:bg-mist">“{s}”</button>)}
          </div>
        </div>
      )}
    </div>
  )
}

function Chips<T extends string>({ value, set, opts }: { value: T; set: (v: T) => void; opts: [T, string][] }) {
  return (
    <div className="flex gap-2">
      {opts.map(([k, l]) => <button key={k} onClick={() => set(k)} className={`chip ${value === k ? 'border-navy bg-navy text-white' : 'border-line bg-white text-navy'}`}>{l}</button>)}
    </div>
  )
}

function Customers({ tick, open, onCreated, total }: { tick: number; open: (id: number) => void; onCreated: () => void; total?: number }) {
  const [q, setQ] = useState('')
  const [list, setList] = useState<Customer[]>([])
  const [adding, setAdding] = useState(false)
  const [f, setF] = useState<'all' | 'due' | 'clear'>('all')
  useEffect(() => { const t = setTimeout(() => api.customers(q).then(setList), 200); return () => clearTimeout(t) }, [q, tick])
  const rows = list.filter((c) => f === 'all' || (f === 'due' ? c.balance > 0 : c.balance <= 0))
  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3 md:gap-4">
        <label className="flex h-12 w-full items-center gap-2.5 rounded-[10px] border border-line bg-white px-3.5 md:w-[380px]">
          <Icon n="search" className="size-[18px] flex-none text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Grahak ka naam" aria-label="Search customers" className="min-w-0 flex-1 bg-transparent outline-none" />
        </label>
        <div className="flex flex-wrap gap-2">
          <Chips value={f} set={setF} opts={[['all', 'Sab'], ['due', 'Baaki'], ['clear', 'Clear']]} />
          <button onClick={() => setAdding(!adding)} className="chip border-due bg-due text-white">+ Naya grahak</button>
        </div>
      </div>
      {adding && <AddCustomer done={() => { setAdding(false); onCreated() }} />}
      <div>
        <div className="eyebrow hidden grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)_180px] gap-4 border-b-2 border-ink pb-2.5 tracking-[0.12em] md:grid">
          <div>Grahak</div><div>Phone</div><div>Last entry</div><div className="text-right">Hisaab</div>
        </div>
        <ul className="border-t-2 border-ink md:border-t-0">
          {rows.map((c) => {
            const due = c.balance > 0
            const tg = due ? { tag: 'BAAKI', cls: 'bg-due-soft text-due', text: 'text-due' } : c.balance < 0 ? { tag: 'ADVANCE', cls: 'bg-got-soft text-got', text: 'text-got' } : { tag: 'CLEAR', cls: 'bg-mist text-navy', text: 'text-navy' }
            return (
              <li key={c.id}>
                <button onClick={() => open(c.id)} className="grid min-h-16 w-full grid-cols-[40px_minmax(0,1fr)_auto] items-center gap-3 border-b border-line text-left hover:bg-white/60 md:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)_180px] md:gap-4">
                  <div className="flex items-center gap-3">
                    <span className="grid size-10 flex-none place-items-center rounded-full bg-mist font-display text-sm font-extrabold text-navy">{initials(c.name)}</span>
                    <span className="hidden truncate text-[17px] font-semibold md:block">{c.name}</span>
                  </div>
                  <div className="min-w-0 md:hidden"><div className="truncate font-semibold">{c.name}</div><div className="text-[13px] text-muted">{c.last_activity ? when(c.last_activity) : 'Abhi koi entry nahi'}</div></div>
                  <div className="hidden font-mono text-[15px] text-muted md:block">{c.phone || '—'}</div>
                  <div className="hidden text-[15px] text-muted md:block">{c.last_activity ? when(c.last_activity) : '—'}</div>
                  <div className="flex flex-col items-end gap-1 md:flex-row md:items-center md:justify-end md:gap-2.5">
                    <span className={`tag order-2 text-[10px] md:order-1 md:text-[11px] ${tg.cls}`}>{tg.tag}</span>
                    <span className={`order-1 font-mono font-semibold md:order-2 md:text-[17px] ${tg.text}`}>{rs(c.balance)}</span>
                  </div>
                </button>
              </li>
            )
          })}
          {!rows.length && <li className="p-6 text-center text-muted">Koi grahak nahi mila</li>}
        </ul>
        {total !== undefined && (
          <div className="-mt-px flex justify-between gap-4 border-t-2 border-ink pt-3.5">
            <div className="eyebrow tracking-[0.12em]">Total due</div>
            <div className="font-mono text-[19px] font-bold text-navy">{rs(total)}</div>
          </div>
        )}
      </div>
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
  const cls = 'h-11 rounded-[10px] border border-line bg-white px-3 outline-none focus:border-navy'
  return (
    <form onSubmit={submit} className="card grid gap-2 p-4 sm:grid-cols-4">
      <input required className={cls} placeholder="Naam" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      <input className={cls} placeholder="Phone (optional)" inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
      <input className={cls} placeholder="Purana baaki ₹" type="number" min="0" step="any" value={f.opening_balance} onChange={(e) => setF({ ...f, opening_balance: e.target.value })} />
      <button className="btn-red">Save karo</button>
      {err && <p className="text-sm text-due sm:col-span-4">{err}</p>}
    </form>
  )
}

function CustomerDetail({ id, tick, back }: { id: number; tick: number; back: () => void }) {
  const [c, setC] = useState<(Customer & { transactions: Tx[] }) | null>(null)
  const [remindLink, setRemindLink] = useState('')
  useEffect(() => { api.customer(id).then(setC); api.remind(id).then((r) => setRemindLink(r.link)).catch(() => {}) }, [id, tick])
  if (!c) return <p className="text-muted">Loading…</p>
  const credit = c.transactions.filter((t) => t.type === 'CREDIT').reduce((s, t) => s + t.amount, 0)
  const paid = c.transactions.filter((t) => t.type === 'PAYMENT').reduce((s, t) => s + t.amount, 0)
  return (
    <div className="flex flex-col gap-6">
      <button onClick={back} className="self-start font-display font-bold text-navy underline">← Saare grahak</button>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <span className="grid size-16 place-items-center rounded-full bg-navy font-display text-2xl font-black tracking-[-0.04em] text-gold">{initials(c.name)}</span>
          <div><h2 className="font-display text-[26px] font-bold tracking-[-0.02em] text-navy">{c.name}</h2>{c.phone && <p className="font-mono text-muted">{c.phone}</p>}</div>
        </div>
        {c.balance > 0 && remindLink && <a href={remindLink} target="_blank" rel="noreferrer" className="flex h-11 items-center rounded-xl bg-got px-5 font-display font-bold text-white no-underline">💬 WhatsApp reminder bhejo</a>}
      </div>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-6">
        <Stat label="Purana baaki" value={rs(c.opening_balance)} />
        <Stat label="Udhaar diya" value={rs(credit)} kind="due" />
        <Stat label="Payment mila" value={rs(paid)} kind="got" />
        <Stat label="Abhi baaki" value={rs(c.balance)} kind="gold" />
      </div>
      <section>
        <SectionHead title="Khata" />
        <ul>{c.transactions.map((t) => <TxRow key={t.id} t={t} showName={false} />)}</ul>
        {!c.transactions.length && <p className="py-6 text-center text-muted">Abhi koi entry nahi</p>}
      </section>
    </div>
  )
}

function Transactions({ tick }: { tick: number }) {
  const [list, setList] = useState<Tx[]>([])
  const [f, setF] = useState<'all' | 'CREDIT' | 'PAYMENT'>('all')
  useEffect(() => { api.transactions().then(setList) }, [tick])
  const day = (iso: string) => when(iso).split(', ')[0]
  const rows = list.filter((t) => f === 'all' || t.type === f)
  return (
    <div className="flex flex-col gap-4">
      <Chips value={f} set={setF} opts={[['all', 'Sab'], ['CREDIT', 'Udhaar'], ['PAYMENT', 'Jama']]} />
      <ul>
        {rows.map((t, i) => (
          <li key={t.id} className="list-none">
            {(i === 0 || day(rows[i - 1].created_at) !== day(t.created_at)) &&
              <div className="border-b-2 border-ink pb-1.5 pt-4 font-display text-base font-bold tracking-[-0.02em] text-navy md:pb-2.5 md:pt-5 md:text-[19px]">{day(t.created_at)}</div>}
            <ul><TxRow t={t} clock /></ul>
          </li>
        ))}
      </ul>
      {!rows.length && <p className="py-6 text-center text-muted">Koi entry nahi</p>}
    </div>
  )
}

function Settings({ me, logout, lang, setLang, shopOpen, busy, onClose }: { me: Shop | null; logout: () => void; lang: Lang; setLang: (l: Lang) => void; shopOpen: boolean | null; busy: boolean; onClose: () => void }) {
  return (
    <div className="grid items-start gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] md:gap-6">
      <div className="flex flex-col gap-4">
        <section className="card flex items-center justify-between gap-3 p-4 md:p-6">
          <div className="min-w-0"><h2 className="truncate font-display text-[19px] font-semibold text-navy">{me?.name ?? '…'}</h2>
            <p className="text-[15px] text-muted">{me?.owner ? `${me.owner} · ` : ''}{me?.phone}</p></div>
          <button onClick={logout} className="btn-line flex-none">Logout</button>
        </section>
        <section className="card flex flex-col gap-4 p-4 md:p-6">
          <div><h2 className="font-display text-[19px] font-semibold text-navy">Bhasha</h2><p className="text-[15px] text-muted">App aur awaaz, dono isi bhasha mein</p></div>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(LANGS) as Lang[]).map((k) => (
              <button key={k} onClick={() => setLang(k)} aria-pressed={lang === k} className={`chip h-11 px-[18px] text-[15px] ${lang === k ? 'border-navy bg-navy text-white' : 'border-line bg-white text-navy'}`}>{LANGS[k].label}</button>
            ))}
          </div>
          <p className="text-sm text-muted">Hindi Devanagari mein sunti hai (hi-IN); Hinglish Indian English mein (en-IN). Jawab Hindi mein bolti hai.</p>
        </section>
        {shopOpen && <button disabled={busy} onClick={onClose} className="btn-line self-start"><Icon n="power" />Dukaan band karo</button>}
      </div>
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
    <section className="card flex flex-col gap-4 p-4 md:p-6">
      <div className="flex items-start justify-between gap-4">
        <div><h2 className="font-display text-[19px] font-semibold text-navy">Owner voice lock</h2>
          <p className="text-[15px] text-muted">Sirf maalik ki awaaz se entry · {prof ? 'On' : 'Off'}</p></div>
        <span className={`relative h-8 w-14 flex-none rounded-full transition-colors ${prof ? 'bg-got' : 'bg-line'}`} aria-hidden>
          <span className={`absolute left-1 top-1 size-6 rounded-full bg-white transition-transform duration-200 ${prof ? 'translate-x-6' : ''}`} />
        </span>
      </div>
      <p className="text-[15px]">Teen baar yeh line boliye: <i>“{ENROLL_LINE}”</i></p>
      {!canListen && <p className="text-sm text-due">Is browser mein mic nahi chalta. Chrome use kariye.</p>}
      <div className="flex flex-wrap gap-2">
        <button disabled={rec || !canListen} onClick={addSample} className="btn-red">{prof ? 'Dobara record karo' : `Sample record karo (${prints.length}/3)`}</button>
        {prof && <button disabled={rec} onClick={test} className="btn-line">Meri awaaz test karo</button>}
        {prof && <button disabled={rec} onClick={() => { VP.saveProfile(null); setProf(null); setMsg('Voice lock band.') }} className="btn-line">Lock band karo</button>}
      </div>
      {msg && <p className="rounded-[10px] bg-mist px-3 py-2 text-sm text-navy">{msg}</p>}
      <p className="text-xs text-muted">Sirf is phone/browser par save hota hai. Yeh halka check hai: shor mein kabhi galat mana kar sakta hai, aur recording se dhokha ho sakta hai. Screen ke buttons aur typing lock se bahar hain (phone maalik ke paas hai).</p>
    </section>
  )
}

function Notes({ tick, onChange }: { tick: number; onChange: () => void }) {
  const [d, setD] = useState<{ notes: Note[]; missed_report: string; forgot: string[] } | null>(null)
  const load = useCallback(() => { api.notes().then(setD) }, [])
  useEffect(load, [load, tick])
  if (!d) return <p className="text-muted">Loading…</p>
  const open = d.notes.filter((n) => !n.done)
  const day = (iso: string | null) => (iso ? new Date(iso + 'T00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' }) : 'Kabhi bhi')
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 md:grid-cols-2 md:gap-6">
        <section className="rounded-xl bg-navy p-4 text-white md:p-6">
          <div className="eyebrow mb-3 !text-mist">Kya bhool raha hoon?</div>
          {d.forgot.length ? <ol className="list-decimal space-y-1.5 pl-5 text-[17px]">{d.forgot.map((x, i) => <li key={i}>{x}</li>)}</ol> : <p className="text-mist">Sab theek hai, kuch pending nahi.</p>}
        </section>
        <section className="card p-4 md:p-6">
          <div className="eyebrow mb-3">Maal khatam · kya maanga gaya</div>
          <p className="text-[17px]">{d.missed_report}</p>
        </section>
      </div>
      <section>
        <SectionHead title={`Reminders (${open.length})`} />
        <ul>
          {open.map((n) => (
            <li key={n.id} className="flex min-h-16 items-center justify-between gap-3 border-b border-line py-2">
              <div className="min-w-0">
                <div className="font-semibold">{n.kind === 'missed' ? `${n.customer_name ?? 'Grahak'} ne ${n.item ?? 'maal'} maanga` : n.text}</div>
                <div className="text-sm text-muted"><span className={`tag mr-2 text-[10px] ${n.kind === 'missed' ? 'bg-gold/30 text-navy' : 'bg-mist text-navy'}`}>{n.kind === 'missed' ? 'MAAL' : 'YAAD'}</span>{day(n.due)}{n.customer_name && n.kind === 'todo' ? ` · ${n.customer_name}` : ''}</div>
              </div>
              <button onClick={() => api.noteDone(n.id).then(() => { load(); onChange() })} className="btn-line h-10 flex-none px-3 text-sm">✓ Ho gaya</button>
            </li>
          ))}
        </ul>
        {!open.length && <p className="py-6 text-center text-muted">Koi reminder nahi. Boliye: “Kal Mohan ko paise dene hain”</p>}
      </section>
    </div>
  )
}
