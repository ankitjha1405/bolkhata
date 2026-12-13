import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'
import { api, auth, rs, when, type Shop, type Customer, type Dashboard, type Note, type Preview, type Tx, type Item, type Bill, type Suggest } from './api'
import { LANGS, canListen, stopSpeaking, lastAlternatives, lastUnclear, listen, speak, wake, type Lang, type Listener } from './voice'
import * as VP from './voiceprint'

type Page = 'talk' | 'overview' | 'customers' | 'stock' | 'transactions' | 'notes' | 'settings'
type Phase = 'idle' | 'speaking' | 'listening' | 'waiting' | 'thinking'
const SAMPLES_EN = [ // phrases the parser understands in English
  'Ramesh 250 credit',
  'Suresh paid 200',
  'Mohan paid 500 back',
  'Mohan 200, Suresh paid 500 and Sunita 150',
  'todays summary',
  'open the shop',
]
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
type Tr = (hinglish: string, english: string) => string
const LangCtx = createContext<Lang>('hinglish')
/** Every visible word goes through tr(hinglish, english), switched by Bhasha in Profile. */
const useT = (): Tr => { const l = useContext(LangCtx); return (h, e) => (l === 'en' ? e : h) }
/** Voice lock: entry sentences (3+ words) must be measurable as the owner; short replies like "haan" just must not mismatch. */
const ownerSaid = (t: string) => VP.isOwner(t.trim().split(/\s+/).length >= 3)
const store = { get: (k: string) => { try { return localStorage.getItem(k) } catch { return null } }, set: (k: string, v: string) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } } }

// lucide-style strokes, as in the design
const I: Record<string, string[]> = {
  talk: ['M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z', 'M19 10v2a7 7 0 0 1-14 0v-2', 'M12 19v3'],
  overview: ['M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8', 'M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z'],
  customers: ['M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2', 'M9 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z', 'M22 21v-2a4 4 0 0 0-3-3.87', 'M16 3.13a4 4 0 0 1 0 7.75'],
  transactions: ['M4 2v20l2-1 2 1 2-1 2 1 2-1 2 1 2-1 2 1V2l-2 1-2-1-2 1-2-1-2 1-2-1-2 1Z', 'M16 8h-6a2 2 0 1 0 0 4h4a2 2 0 1 1 0 4H8', 'M12 17.5v-11'],
  stock: ['M21 8 12 3 3 8v8l9 5 9-5z', 'M3 8l9 5 9-5', 'M12 13v8'],
  notes: ['M9 11l3 3 8-8', 'M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h9'],
  settings: ['M12 3a5 5 0 1 0 0 10 5 5 0 0 0 0-10Z', 'M20 21a8 8 0 0 0-16 0'],
  power: ['M12 2v10', 'M18.4 6.6a9 9 0 1 1-12.77.04'],
  search: ['M11 3a8 8 0 1 0 0 16 8 8 0 0 0 0-16Z', 'm21 21-4.3-4.3'],
}
const Icon = ({ n, className = 'size-[18px]' }: { n: string; className?: string }) => (
  <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth={2.25} strokeLinecap="round" strokeLinejoin="round" aria-hidden>{I[n].map((d) => <path key={d} d={d} />)}</svg>
)
const tagOf = (credit: boolean, tr: Tr) => credit
  ? { tag: tr('UDHAAR', 'CREDIT'), cls: 'bg-due-soft text-due', text: 'text-due', sign: '+' }
  : { tag: tr('JAMA', 'PAID'), cls: 'bg-got-soft text-got', text: 'text-got', sign: '−' }
const initials = (n: string) => n.split(' ').map((w) => w[0]).slice(0, 2).join('').toUpperCase()
const time = (iso: string) => when(iso).split(', ').pop()!

const navOf = (tr: Tr): [Page, string, string][] => [['overview', tr('Ghar', 'Home'), tr('Aaj ki dukaan', "Today's shop")], ['customers', tr('Khata', 'Customers'), tr('Grahak', 'Customers')], ['stock', tr('Maal', 'Stock'), tr('Dukaan ka saaman', 'Shop items')],
  ['talk', tr('Bolo', 'Speak'), tr('Bolke entry', 'Voice entry')], ['transactions', tr('Hisab', 'Transactions'), tr('Saari entries', 'All entries')], ['settings', tr('Aap', 'Profile'), tr('Settings', 'Settings')]]

export default function App() {
  const [shop, setShop] = useState<Shop | null>(null)
  const [authed, setAuthed] = useState(!!auth.token())
  const [justIn, setJustIn] = useState(false) // fresh login: open the shop automatically
  const [lang, setLang] = useState<Lang>(store.get('lang') === 'en' ? 'en' : 'hinglish')
  const pickLang = (l: Lang) => { store.set('lang', l); setLang(l) } // saved first so the refetch below already uses it
  useEffect(() => { if (authed) api.me().then(setShop).catch(() => {}) }, [authed])
  const logout = () => { auth.set(null); setShop(null); setAuthed(false); setJustIn(false) }
  return (
    <LangCtx.Provider value={lang}>
      {authed ? <Ledger shop={shop} logout={logout} lang={lang} setLang={pickLang} autoOpen={justIn} />
        : <Login done={(t, s) => { auth.set(t); setShop(s); setJustIn(true); setAuthed(true) }} />}
    </LangCtx.Provider>
  )
}

const SHOP_TYPES: [string, string, string][] = [['kirana', 'Kirana / General store', 'Kirana / General store'], ['sabzi', 'Sabzi aur phal', 'Vegetables & fruits'],
  ['dairy', 'Doodh, dairy aur bakery', 'Dairy & bakery'], ['stationery', 'Stationery', 'Stationery'], ['paan', 'Paan, chai aur snacks', 'Paan, tea & snacks'], ['other', 'Kuch aur', 'Something else']]

/** Phone photos are several MB; send a 1400px JPEG (fits the server limit, still readable). */
async function shrink(file: File): Promise<string> {
  const img = await createImageBitmap(file)
  const k = Math.min(1, 1400 / Math.max(img.width, img.height))
  const cv = document.createElement('canvas')
  cv.width = Math.round(img.width * k); cv.height = Math.round(img.height * k)
  cv.getContext('2d')!.drawImage(img, 0, 0, cv.width, cv.height)
  return cv.toDataURL('image/jpeg', 0.85).split(',')[1]
}

function Login({ done }: { done: (token: string, shop: Shop) => void }) {
  const tr = useT()
  const [mode, setMode] = useState<'login' | 'signup'>('login')
  const [f, setF] = useState({ shop_name: '', owner: '', phone: '', pin: '', pin2: '', email: '', otp: '', demo: false, shop_type: '', staff: '', daily_customers: '' })
  const [sent, setSent] = useState('') // email the OTP went to
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setF({ ...f, [k]: e.target instanceof HTMLInputElement && e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr('')
    if (mode === 'signup' && f.pin !== f.pin2) return setErr(tr('Dono PIN ek jaise nahi hain.', 'The two PINs do not match.'))
    setBusy(true)
    try {
      if (mode === 'signup' && sent !== f.email) {
        const o = await api.otp(f.email)
        setSent(f.email); setF({ ...f, otp: o.dev_code || '' })
      } else {
        const r = mode === 'login' ? await api.login(f.phone, f.pin)
          : await api.signup({ shop_name: f.shop_name, owner: f.owner || undefined, phone: f.phone, pin: f.pin, email: f.email, otp: f.otp, demo: f.demo, shop_type: f.shop_type, staff: f.staff, daily_customers: f.daily_customers })
        done(r.token, r.shop)
      }
    } catch (e) { setErr((e as Error).message) }
    setBusy(false)
  }
  const cls = 'h-12 w-full rounded-[10px] border border-line bg-white px-3 text-[16px] outline-none focus:border-navy'
  const pin = { inputMode: 'numeric' as const, pattern: '\\d{4,6}', minLength: 4, maxLength: 6, type: 'password', required: true, title: tr('4 se 6 ankon ka PIN', '4 to 6 digit PIN') }
  return (
    <div className="grid min-h-screen place-items-center px-4 py-10">
      <form onSubmit={submit} className="card flex w-full max-w-[400px] flex-col gap-3 p-6">
        <Logo className="mb-2 text-3xl" />
        <h1 className="font-display text-[24px] font-extrabold text-navy">{mode === 'login' ? tr('Login karein', 'Log in') : tr('Naya khata banaiye', 'Create an account')}</h1>
        {mode === 'signup' && <>
          <label className="grid gap-1 text-sm text-muted">{tr('Dukaan ka naam', 'Shop name')}<input required maxLength={80} className={cls} value={f.shop_name} onChange={set('shop_name')} autoComplete="organization" /></label>
          <label className="grid gap-1 text-sm text-muted">{tr('Dukaan kis cheez ki hai?', 'What kind of shop?')}
            <select required className={cls} value={f.shop_type} onChange={set('shop_type')}>
              <option value="" disabled>{tr('Chuniye', 'Choose')}</option>
              {SHOP_TYPES.map(([id, h, e]) => <option key={id} value={id}>{tr(h, e)}</option>)}
            </select></label>
          <div className="grid grid-cols-2 gap-3">
            <label className="grid gap-1 text-sm text-muted">{tr('Kitne log app chalayenge?', 'People using the app')}
              <select required className={cls} value={f.staff} onChange={set('staff')}>
                <option value="" disabled>{tr('Chuniye', 'Choose')}</option>
                {[['1', tr('Sirf main', 'Just me')], ['2', '2'], ['3-5', '3–5'], ['6+', '6+']].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select></label>
            <label className="grid gap-1 text-sm text-muted">{tr('Roz kitne grahak?', 'Customers a day')}
              <select required className={cls} value={f.daily_customers} onChange={set('daily_customers')}>
                <option value="" disabled>{tr('Chuniye', 'Choose')}</option>
                {['<20', '20-50', '50-100', '100+'].map((v) => <option key={v} value={v}>{v.replace('-', '–')}</option>)}
              </select></label>
          </div>
          <label className="grid gap-1 text-sm text-muted">{tr('Aapka naam (optional)', 'Your name (optional)')}<input maxLength={80} className={cls} value={f.owner} onChange={set('owner')} autoComplete="name" /></label>
        </>}
        <label className="grid gap-1 text-sm text-muted">{tr('Mobile number', 'Mobile number')}<input required inputMode="tel" autoComplete="tel" className={cls} placeholder="98765 43210" value={f.phone} onChange={set('phone')} /></label>
        <label className="grid gap-1 text-sm text-muted">{tr('PIN (4–6 ank)', 'PIN (4–6 digits)')}<input {...pin} className={cls} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} value={f.pin} onChange={set('pin')} /></label>
        {mode === 'signup' && <>
          <label className="grid gap-1 text-sm text-muted">{tr('PIN dobara', 'Confirm PIN')}<input {...pin} className={cls} autoComplete="new-password" value={f.pin2} onChange={set('pin2')} /></label>
          <label className="grid gap-1 text-sm text-muted">Email<input required type="email" maxLength={120} autoComplete="email" className={cls} value={f.email} onChange={set('email')} /></label>
          {sent && sent === f.email && <label className="grid gap-1 text-sm text-muted">{tr(`${sent} par aaya 6 ank ka OTP`, `6-digit code sent to ${sent}`)}
            <input required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} className={cls} value={f.otp} onChange={set('otp')} />
            <button type="button" onClick={() => setSent('')} className="justify-self-start text-xs font-semibold text-navy underline">{tr('OTP dobara bhejo', 'Resend code')}</button></label>}
          <label className="flex items-center gap-2 text-sm text-muted"><input type="checkbox" checked={f.demo} onChange={set('demo')} className="size-4" />{tr('Sample grahak daal do (try karne ke liye)', 'Add sample customers (to try it out)')}</label>
        </>}
        {err && <p role="alert" className="text-sm text-due">{err}</p>}
        <button disabled={busy} className="btn-red h-12">{busy ? tr('Ruko…', 'Wait…') : mode === 'login' ? tr('Login', 'Log in') : sent !== f.email ? tr('Email par OTP bhejo', 'Send code to email') : tr('Verify karke khata banao', 'Verify and create account')}</button>
        <button type="button" onClick={() => { setMode(mode === 'login' ? 'signup' : 'login'); setErr('') }} className="text-sm font-semibold text-navy underline">
          {mode === 'login' ? tr('Naya khata banaiye', 'Create a new account') : tr('Pehle se khata hai? Login', 'Already have an account? Log in')}</button>
      </form>
    </div>
  )
}

function Ledger({ shop: me, logout, lang, setLang, autoOpen }: { shop: Shop | null; logout: () => void; lang: Lang; setLang: (l: Lang) => void; autoOpen: boolean }) {
  const tr = useT()
  const NAV = navOf(tr)
  const [page, setPage] = useState<Page>('overview')
  const [dash, setDash] = useState<Dashboard | null>(null)
  const [openCustomer, setOpenCustomer] = useState<number | null>(null)
  const [tick, setTick] = useState(0) // bump to refetch lists
  const [talkTick, setTalkTick] = useState(0) // bump = open Bolo and start listening
  const [err, setErr] = useState('')
  const [shopOpen, setShopOpen] = useState<boolean | null>(null)
  const [shopBusy, setShopBusy] = useState(false)
  const refresh = useCallback(() => { api.dashboard().then(setDash).catch((e) => setErr(e.message)); setTick((t) => t + 1) }, [])
  useEffect(refresh, [refresh, lang]) // server-made text (reminders, reports) follows the language
  useEffect(() => { // shutter starts down; fresh login opens the shop so it rolls up instead of slamming shut
    api.shop().then((r) => (r.open || !autoOpen ? setShopOpen(r.open) : api.shopAction('open').then((o) => { setShopOpen(o.open); refresh() })))
      .catch(() => setShopOpen(false))
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const go = (p: Page) => { setPage(p); setOpenCustomer(null) }
  const talk = () => { go('talk'); setTalkTick((t) => t + 1) }
  const shop = async (action: 'open' | 'close') => {
    setShopBusy(true)
    try { const r = await api.shopAction(action); setShopOpen(r.open); refresh(); void speak(r.say, lang) } catch (e) { setErr((e as Error).message) }
    setShopBusy(false)
  }
  const closed = shopOpen === false
  const opening = autoOpen && shopOpen === null // only on fresh login: shutter starts down and rolls up
  // reload: snap to the saved state with no animation; animate only after the first state is shown
  const [animate, setAnimate] = useState(autoOpen)
  useEffect(() => { if (shopOpen !== null && !animate) requestAnimationFrame(() => setAnimate(true)) }, [shopOpen, animate])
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
        <div className="flex-1 px-4 pb-44 pt-6 md:p-8 md:pb-32">
          {err && <div className="mb-4 rounded-xl border border-due bg-due-soft p-3 text-ink">{tr('Server se connect nahi ho paaya', 'Could not reach the server')}: {err}. <button className="font-semibold underline" onClick={() => { setErr(''); refresh() }}>{tr('Dobara try karo', 'Retry')}</button></div>}
          {page === 'talk' && <Assistant lang={lang} onSaved={refresh} openCustomer={openCust} shopOpen={shopOpen} setShopOpen={setShopOpen} startTick={closed ? 0 : talkTick} />}
          {page === 'overview' && <div className="flex flex-col gap-8"><Overview dash={dash} seeAll={() => go('transactions')} onStart={talk} />{!(dash && !dash.customer_count) && <Notes tick={tick} onChange={refresh} onStart={talk} />}</div>}
          {page === 'customers' && (openCustomer
            ? <CustomerDetail id={openCustomer} tick={tick} back={() => setOpenCustomer(null)} onStart={talk} onSaved={refresh} />
            : <Customers tick={tick} open={setOpenCustomer} onCreated={refresh} total={dash?.total_outstanding} onStart={talk} />)}
          {page === 'stock' && <Stock lang={lang} />}
          {page === 'transactions' && <Transactions tick={tick} onStart={talk} />}
          {page === 'settings' && <Settings me={me} logout={logout} lang={lang} setLang={setLang} shopOpen={shopOpen} busy={shopBusy} onClose={() => shop('close')} />}
        </div>
      </main>

      <nav className="fixed inset-x-0 bottom-0 z-10 grid grid-cols-5 border-t border-line bg-paper pb-[env(safe-area-inset-bottom)] md:hidden">
        {NAV.filter(([p]) => p !== 'talk').map(([p, l]) => (
          <button key={p} onClick={() => go(p)} className={`flex flex-col items-center gap-0.5 py-2 font-display text-[11px] font-bold ${page === p ? 'text-due' : 'text-muted'}`}>
            <Icon n={p} className="size-5" />{l}
          </button>
        ))}
      </nav>

      {/* Bolo: one floating mic on every page (not in the nav) */}
      <button onClick={talk} aria-label={tr('Bolo: voice entry', 'Speak: voice entry')}
        className="fixed bottom-[calc(76px+env(safe-area-inset-bottom))] right-4 z-30 flex items-center gap-2 rounded-full bg-due py-3 pl-4 pr-5 font-display text-lg font-extrabold text-white shadow-[0_8px_24px_rgba(200,40,40,0.45)] ring-4 ring-white transition hover:scale-105 hover:bg-due-dark md:bottom-8 md:right-8 md:py-4 md:pl-5 md:pr-7 md:text-xl">
        <span className="relative grid size-9 place-items-center md:size-10">
          {page !== 'talk' && <span className="ring-pulse absolute inset-0 rounded-full border-2 border-white/80" />}
          <Icon n="talk" className="relative size-7 md:size-8" />
        </span>
        {tr('Bolo', 'Speak')}
      </button>

      {/* Closed shop = rolling shutter: rolls down on close, rolls up (bottom to top) on open */}
      <div aria-hidden={!closed && !opening} inert={!closed && !opening}
        className={`shutter fixed inset-0 z-30 flex flex-col px-6 py-8 text-white md:px-12 ${animate ? 'transition-transform duration-[1400ms] ease-[cubic-bezier(0.65,0,0.35,1)]' : ''} ${closed || opening ? 'translate-y-0' : 'pointer-events-none -translate-y-full'}`}>
        <span className="shutter-bar" aria-hidden />
        <Logo className="text-2xl" light />
        <div className="flex max-w-[760px] flex-1 flex-col items-start justify-center gap-6 self-start rounded-xl bg-navy/90 p-6 md:my-auto md:max-h-fit md:p-10">
          <div className="rounded bg-gold px-2.5 py-1.5 font-display text-[13px] font-extrabold tracking-[0.12em] text-navy">{!closed ? tr('KHUL RAHI HAI', 'OPENING') : tr('BAND', 'CLOSED')}</div>
          <h2 className="font-display text-6xl font-black leading-[0.92] tracking-[-0.05em] md:text-[104px]">{!closed ? tr('Dukaan khul rahi hai…', 'Your shop is opening…') : tr('Dukaan band hai.', 'Shop is closed.')}</h2>
          <p className="text-[19px] leading-relaxed text-mist">{!closed ? tr('Shutter utth raha hai. Aapka khata taiyaar ho raha hai.', 'Raising the shutter. Getting your ledger ready.') : tr('Shutter uthaiye. Aapka khata taiyaar hai.', 'Raise the shutter. Your ledger is ready.')}</p>
          {!opening && <button disabled={shopBusy || !closed} onClick={() => shop('open')} className="btn-red mt-2 h-14 px-8 text-lg"><Icon n="power" className="size-5" />{shopBusy ? tr('Khol rahi hoon…', 'Opening…') : tr('Dukaan kholo', 'Open shop')}</button>}
        </div>
      </div>
    </div>
  )
}

const Logo = ({ className = '', light = false }: { className?: string; light?: boolean }) => (
  <div className={`font-display font-black leading-none tracking-[-0.055em] ${light ? 'text-white' : 'text-navy'} ${className}`}>BolKhata<span className={light ? 'text-gold' : 'text-due'}>.</span></div>
)

function ShopCard({ open, busy, onClose, className = '' }: { open: boolean | null; busy: boolean; onClose: () => void; className?: string }) {
  const tr = useT()
  return (
    <div className={`card flex flex-col gap-3 p-4 ${className}`}>
      <div className="flex flex-col gap-1">
        <div className="eyebrow tracking-[0.12em]">{tr('Meri dukaan', 'My shop')}</div>
        <div className={`flex items-center gap-1.5 text-sm font-medium ${open ? 'text-got' : 'text-muted'}`}><span className={`size-2 rounded-full ${open ? 'bg-got' : 'bg-muted'}`} />{open ? tr('Khuli hai', 'Open') : open === false ? tr('Band hai', 'Closed') : '…'}</div>
      </div>
      {open && <button disabled={busy} onClick={onClose} className="btn-line whitespace-nowrap px-3 text-sm"><Icon n="power" className="size-4" />{tr('Dukaan band karo', 'Close shop')}</button>}
      {VP.loadProfile() && <div className="text-xs text-muted">🔒 {tr('Voice lock on', 'Voice lock on')}</div>}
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
  const tr = useT()
  const g = tagOf(t.type === 'CREDIT', tr)
  const note = t.description || (t.type === 'CREDIT' ? tr('Udhaar diya', 'Credit given') : tr('Payment mila', 'Payment received'))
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

// Flat brand illustrations (navy / red / gold on cream), one per screen
const ART: Record<string, React.ReactNode> = {
  shop: <>{/* shop front with shutter half up */}
    <rect x="30" y="40" width="140" height="96" rx="6" fill="#fff" stroke="#202C43" strokeWidth="3" />
    <path d="M22 40h156l-10-24H32z" fill="#D84C38" stroke="#202C43" strokeWidth="3" strokeLinejoin="round" />
    <path d="M46 16v24M78 16v24M110 16v24M142 16v24" stroke="#202C43" strokeWidth="2" opacity=".35" />
    <rect x="48" y="58" width="104" height="44" rx="3" fill="#D9E2E5" stroke="#202C43" strokeWidth="2.5" />
    {[64, 72, 80, 88].map((y) => <path key={y} d={`M48 ${y}h104`} stroke="#202C43" strokeWidth="1.5" opacity=".4" />)}
    <rect x="60" y="108" width="80" height="14" rx="3" fill="#D7A83D" stroke="#202C43" strokeWidth="2.5" />
    <circle cx="100" cy="115" r="2.5" fill="#202C43" /></>,
  people: <>{/* two customers and a khata book */}
    <circle cx="70" cy="52" r="16" fill="#D9E2E5" stroke="#202C43" strokeWidth="3" /><path d="M42 112c0-18 12-30 28-30s28 12 28 30" fill="#D9E2E5" stroke="#202C43" strokeWidth="3" />
    <circle cx="128" cy="58" r="14" fill="#D7A83D" stroke="#202C43" strokeWidth="3" /><path d="M104 112c0-16 10-26 24-26s24 10 24 26" fill="#D7A83D" stroke="#202C43" strokeWidth="3" />
    <rect x="62" y="104" width="76" height="30" rx="4" fill="#D84C38" stroke="#202C43" strokeWidth="3" /><path d="M100 104v30" stroke="#202C43" strokeWidth="2.5" />
    <path d="M150 30l4 8 8 4-8 4-4 8-4-8-8-4 8-4z" fill="#D84C38" /></>,
  book: <>{/* open ledger with a pen */}
    <path d="M28 40c24-8 48-8 72 4 24-12 48-12 72-4v88c-24-8-48-8-72 4-24-12-48-12-72-4z" fill="#fff" stroke="#202C43" strokeWidth="3" strokeLinejoin="round" />
    <path d="M100 44v88" stroke="#202C43" strokeWidth="3" />
    {[60, 74, 88, 102].map((y) => <path key={y} d={`M42 ${y}c14-4 30-4 44 0M114 ${y}c14-4 30-4 44 0`} stroke="#202C43" strokeWidth="1.8" opacity=".35" fill="none" />)}
    <rect x="128" y="18" width="12" height="62" rx="3" transform="rotate(35 134 49)" fill="#D7A83D" stroke="#202C43" strokeWidth="2.5" />
    <text x="64" y="122" fontFamily="IBM Plex Mono, monospace" fontWeight="700" fontSize="14" fill="#D84C38">₹</text></>,
  receipt: <>{/* receipt with + and − rows */}
    <path d="M60 16h80v120l-10-6-10 6-10-6-10 6-10-6-10 6-10-6-10 6z" fill="#fff" stroke="#202C43" strokeWidth="3" strokeLinejoin="round" />
    <path d="M74 40h52" stroke="#202C43" strokeWidth="3" />
    <text x="74" y="70" fontFamily="IBM Plex Mono, monospace" fontWeight="700" fontSize="15" fill="#D84C38">+ ₹ ——</text>
    <text x="74" y="94" fontFamily="IBM Plex Mono, monospace" fontWeight="700" fontSize="15" fill="#26765C">− ₹ ——</text>
    <circle cx="150" cy="104" r="20" fill="#D7A83D" stroke="#202C43" strokeWidth="3" /><path d="M150 94v20M140 104h20" stroke="#202C43" strokeWidth="3" strokeLinecap="round" /></>,
  bell: <>{/* reminder bell with a check */}
    <path d="M100 26c-22 0-36 16-36 40v26l-12 16h96l-12-16V66c0-24-14-40-36-40z" fill="#D7A83D" stroke="#202C43" strokeWidth="3" strokeLinejoin="round" />
    <path d="M88 116a12 12 0 0 0 24 0" fill="none" stroke="#202C43" strokeWidth="3" />
    <circle cx="140" cy="40" r="15" fill="#26765C" stroke="#202C43" strokeWidth="3" /><path d="M133 40l5 5 9-10" stroke="#fff" strokeWidth="3" fill="none" strokeLinecap="round" strokeLinejoin="round" /></>,
}

function EmptyState({ art, title, sub, onStart, small = false }: { art: keyof typeof ART; title: string; sub: string; onStart?: () => void; small?: boolean }) {
  const tr = useT()
  return (
    <div className={`flex flex-col items-center justify-center gap-4 text-center ${small ? 'py-8' : 'min-h-[55vh] py-10'}`}>
      <svg viewBox="0 0 200 150" className={small ? 'w-36' : 'w-52 md:w-64'} role="img" aria-hidden>{ART[art]}</svg>
      <h2 className={`font-display font-extrabold tracking-[-0.02em] text-navy ${small ? 'text-xl' : 'text-[26px] md:text-[32px]'}`}>{title}</h2>
      <p className="max-w-[420px] text-[16px] leading-relaxed text-muted">{sub}</p>
      {onStart && <button onClick={onStart} className="btn-red h-12 px-6"><Icon n="talk" />{tr('Pehli entry shuru karo', 'Start your first entry')}</button>}
    </div>
  )
}

const SectionHead = ({ title, action }: { title: string; action?: React.ReactNode }) => (
  <div className="flex items-center justify-between border-b-2 border-ink pb-2.5">
    <h2 className="font-display text-[19px] font-bold tracking-[-0.02em] text-navy md:text-[26px]">{title}</h2>{action}
  </div>
)

function Overview({ dash, seeAll, onStart }: { dash: Dashboard | null; seeAll: () => void; onStart: () => void }) {
  const tr = useT()
  if (dash && !dash.customer_count && !dash.recent.length) return <EmptyState art="shop" onStart={onStart}
    title={tr('Aapki dukaan taiyaar hai', 'Your shop is ready')} sub={tr('Abhi khata khaali hai. Bolo dabaiye aur pehla udhaar ya payment boliye, jaise “Ramesh ko 200 udhaar”.', 'Your ledger is empty. Tap Speak and say your first credit or payment, like “Ramesh 200 credit”.')} />
  const v = (n?: number) => (dash ? rs(n!) : '…')
  return (
    <div className="flex flex-col gap-6 md:gap-8">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-6">
        <Stat label={tr('Aaj ka udhaar', 'Today\'s credit')} value={v(dash?.today_credit)} sub={tr('Udhaar diya', 'Credit given')} kind="due" />
        <Stat label={tr('Aaj mila', 'Received today')} value={v(dash?.today_payments)} sub={tr('Jama hua', 'Paid in')} kind="got" />
        <Stat label={tr('Kul baaki udhaar', 'Total due')} value={v(dash?.total_outstanding)} sub={tr('Grahakon se lena hai', 'To collect from customers')} kind="gold" />
        <Stat label={tr('Grahak', 'Customers')} value={dash ? String(dash.customer_count) : '…'} sub={tr('Khate mein', 'In your ledger')} kind="navy" />
        <Stat label={tr('Aaj cash bikri', 'Cash sales today')} value={v(dash?.today_cash_sales ?? 0)} sub={tr('Cash mein bika', 'Sold for cash')} kind="got" />
        <Stat label={tr('Aaj ka kharcha', 'Expenses today')} value={v(dash?.today_expenses ?? 0)} sub={tr('Chai, auto, packing…', 'Tea, travel, packing…')} kind="due" />
      </div>
      <section>
        <SectionHead title={tr('Recent transactions', 'Recent transactions')} action={<button onClick={seeAll} className="h-10 font-display text-[15px] font-bold text-navy underline">{tr('Sab dekho', 'See all')}</button>} />
        <ul>{dash?.recent.map((t) => <TxRow key={t.id} t={t} />)}</ul>
        {dash && !dash.recent.length && <EmptyState small art="receipt" onStart={onStart} title={tr('Aaj koi entry nahi', 'No entries today')} sub={tr('Bolo dabaiye aur aaj ki pehli entry kariye.', 'Tap Speak and make your first entry today.')} />}
      </section>
    </div>
  )
}

function Assistant({ lang, onSaved, openCustomer, shopOpen, setShopOpen, startTick = 0 }: { lang: Lang; onSaved: () => void; openCustomer: (id: number) => void; shopOpen: boolean | null; setShopOpen: (o: boolean) => void; startTick?: number }) {
  const tr = useT()
  const NUDGE = tr('Kya aap kuch entry karna chahte hain? Bataiye.', 'Do you want to make an entry? Go ahead.')
  const NOT_OWNER = tr('Yeh awaaz maalik ki nahi lagti. Sirf maalik entry kar sakte hain.', "This doesn't sound like the owner. Only the owner can make entries.")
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
        if (!t && lastUnclear) { setBot(tr('Saaf sunai nahi diya, shor bahut hai. Dobara boliye.', "Couldn't hear clearly, too much noise. Please say it again.")); await speak(tr('Saaf sunai nahi diya. Dobara boliye.', "Couldn't hear clearly. Please say it again."), lang); return hear(silenceMs, onSilence) }
        if (!t) return onSilence ? onSilence() : setPhase('waiting')
        if (!ownerSaid(t)) { await speak(NOT_OWNER, lang); setBot(NOT_OWNER); return hear(silenceMs, onSilence) }
        answer.current?.(t)
      })
      .catch((e) => { if (e.message === 'not-allowed') setMicOk(false); setPhase('waiting') })
  }, [lang]) // eslint-disable-line react-hooks/exhaustive-deps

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
      await say(tr('Haan ya nahi boliye.', 'Please say yes or no.'))
    }
    return false
  }

  const handle = async (text: string, id: number, customerId?: number, item?: string): Promise<void> => {
    setHeard(text); setPhase('thinking'); setSaved(null); setLink(null); setTodo(null)
    let p: Preview
    try { p = await api.preview(text, customerId, lastAlternatives[0] === text ? lastAlternatives : [], lastCustomer.current, item) } catch (e) {
      if (!navigator.onLine || e instanceof TypeError) { // network down: keep the sentence, process when back online
        setQueue((q) => [...q, text]); await say(tr('Internet nahi hai. Entry yaad rakh li, net aate hi karenge.', 'No internet. I saved the entry and will add it when you\'re back online.')); setPhase('idle'); return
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
          await say(tr('Kis grahak ki entry thi? Naam boliye, ya cancel boliye.', 'Which customer was it for? Say the name, or say cancel.'))
          const a = await ask()
          if (session.current !== id) return
          const found = (await api.yesno(a)).answer === 'no' ? undefined : (await api.customers(a))[0]
          if (found) { await api.alias(p.name!, found.id); return handle(text, id, found.id) }
        }
        if (!ok) { setPreview(null); await say(tr('Theek hai, entry radd kar di.', 'Okay, entry cancelled.')); break }
        try {
          const r = await api.save({ customer_id: p.customer?.id, new_customer_name: p.customer ? undefined : p.name!, type: p.intent, amount: p.amount!, description: p.items || text, request_id: requestId, cash_part: p.cash_part ?? undefined })
          setPreview(null); setSaved(r.customer); onSaved()
          if (r.customer.phone) setLink({ href: r.receipt_link, label: tr(`${r.customer.name} ko WhatsApp receipt bhejo`, `Send WhatsApp receipt to ${r.customer.name}`) })
          await say(r.say)
        } catch (e) { await say(`${tr('Entry save nahi hui', 'Entry not saved')}: ${(e as Error).message}`) }
        break
      }
      case 'multi': {
        const ok = await yesNo(id)
        if (ok === null) return
        if (!ok) { setPreview(null); await say(tr('Theek hai, sab radd kar diya.', 'Okay, all cancelled.')); break }
        try {
          for (const [i, e] of p.entries!.entries())
            await api.save({ customer_id: e.customer.id, type: e.intent, amount: e.amount, description: e.items || undefined, request_id: `${requestId}-${i}` })
          setPreview(null); onSaved()
          await say(tr(`Ho gaya! ${p.entries!.length} entry save ho gayi.`, `Done! ${p.entries!.length} entries saved.`))
        } catch (e) { await say(`${tr('Kuch entry save nahi hui', 'Some entries were not saved')}: ${(e as Error).message}`) }
        break
      }
      case 'bill': {
        let b: Bill = { status: 'bill', lines: p.lines!, total: p.total!, customer: p.customer ?? null, mode: p.mode ?? null, say: p.say }
        while (b.status === 'bill') {
          const a = await ask()
          if (session.current !== id) return
          try {
            b = await api.bill({ text: a, lines: b.lines.map((l) => ({ item_id: l.item_id, qty: l.qty })), customer_id: b.customer?.id, mode: b.mode, cash_part: b.cash_part, request_id: requestId })
          } catch (e) { await say(`Error: ${(e as Error).message}`); continue }
          if (session.current !== id) return
          setHeard(a); setPreview({ ...p, ...b, intent: 'CREDIT', customer: b.customer ?? undefined })
          await say(b.say)
          if (session.current !== id) return
        }
        setPreview(null)
        if (b.status === 'bill_saved') {
          onSaved()
          if (b.customer) { setSaved(b.customer); lastCustomer.current = b.customer.id }
          if (b.customer?.phone && b.receipt_link) setLink({ href: b.receipt_link, label: tr(`${b.customer.name} ko WhatsApp receipt bhejo`, `Send WhatsApp receipt to ${b.customer.name}`) })
        }
        break
      }
      case 'expense': {
        const ok = await yesNo(id)
        if (ok === null) return
        if (!ok) { setPreview(null); await say(tr('Theek hai, kharcha nahi likha.', 'Okay, expenses not saved.')); break }
        try { const r = await api.expenses(p.expenses!, requestId); setPreview(null); onSaved(); await say(r.say) } catch (e) { await say(`Error: ${(e as Error).message}`) }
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
      case 'remind': setLink({ href: p.link!, label: tr(`${p.customer!.name} ko WhatsApp reminder bhejo`, `Send WhatsApp reminder to ${p.customer!.name}`) }); break
      case 'ambiguous': {
        const a = await ask()
        if (session.current !== id) return
        const pick = a.startsWith('#') ? Number(a.slice(1)) : (await api.customers(a)).find((c) => p.matches!.some((m) => m.id === c.id))?.id
        if (pick) return handle(text, id, pick)
        await say(tr('Grahak nahi mila. Entry radd kar di.', 'Customer not found. Entry cancelled.')); setPreview(null)
        break
      }
      case 'missing_amount': { const a = await ask(); if (session.current === id) return handle(`${text} ${a}`, id, customerId) ; return }
      case 'missing_customer': { const a = await ask(); if (session.current === id) return handle(lang === 'en' ? `${a} ${text}` : `${a} ko ${text}`, id) ; return }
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
    await say(greeted ? 'Hmm?' : tr('Namaste! Aaj kya entry karni hai?', 'Hello! What entry do you want to make today?'))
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

  const stop = () => { session.current++; answer.current = null; barged.current = ''; listener.current?.stop(); stopSpeaking(); setPreview(null); setPhase('idle'); setBot(tr('Ruk gayi. Mic dabaiye aur dobara boliye.', 'Stopped. Tap the mic and speak again.')) }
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
  const label = { idle: tr('Dabao aur bolo', 'Tap and speak'), speaking: tr('BolKhata bol rahi hai…', 'BolKhata is speaking…'), listening: tr('Sun rahi hoon…', 'Listening…'),
    waiting: micOk ? tr('Mic dabaiye ya neeche chuniye', 'Tap the mic or choose below') : tr('Neeche chuniye ya likhiye', 'Choose or type below'), thinking: tr('Samajh rahi hoon…', 'Thinking…') }[phase]
  const g = preview?.intent ? tagOf(preview.intent === 'CREDIT', tr) : null
  return (
    <div className="mx-auto flex max-w-[640px] flex-col items-center gap-6 text-center md:pt-4">
      {!confirming && <>
        <div className="flex flex-col items-center gap-3">
          <div className="hidden font-display text-[44px] font-extrabold leading-[1.12] tracking-[-0.03em] text-navy [text-wrap:balance] md:block">{tr('Aap bolo, khata likhega.', 'You speak, the ledger writes.')}</div>
          <p className="max-w-[460px] text-base leading-relaxed text-muted md:text-[17px]">{tr('Rakam, grahak ka naam, aur udhaar ya jama. Hindi ya Hinglish, jaise aap bolte ho.', 'Amount, customer name, and credit or payment. Just say it the way you talk.')}</p>
        </div>
        <button
          onClick={() => (phase === 'idle' ? start() : phase === 'waiting' && micOk ? hear() : phase === 'listening' ? listener.current?.stop() : stop())}
          aria-label={phase === 'listening' ? tr('Sunna band karo', 'Stop listening') : tr('Bolke entry shuru karo', 'Start voice entry')}
          className={`relative grid size-32 place-items-center rounded-full text-white shadow-[0_6px_16px_rgba(32,44,67,0.22)] transition-colors duration-200 md:size-[136px] ${phase === 'listening' ? 'bg-navy' : 'bg-due hover:bg-due-dark'}`}>
          {phase === 'listening' && <><span className="ring-pulse absolute inset-0 rounded-full border-2 border-navy" /><span className="ring-pulse absolute inset-0 rounded-full border-2 border-navy [animation-delay:.7s]" /></>}
          {phase === 'speaking' || phase === 'thinking'
            ? <svg viewBox="0 0 24 24" className="relative size-11 md:size-12" fill="currentColor" aria-hidden><rect x="6" y="6" width="12" height="12" rx="2" /></svg>
            : <Icon n="talk" className="relative size-11 md:size-12" />}
        </button>
        <div className="text-[15px] font-medium text-muted">{label}</div>
        <label onClick={() => { if (busy) stop() }} className="btn-line flex h-12 cursor-pointer items-center gap-2 px-5 font-display font-bold">📷 {tr('Kaagaz ki photo se entry', 'Entry from a paper note')}
          <input type="file" accept="image/*" capture="environment" className="sr-only" onChange={async (e) => {
            const f = e.target.files?.[0]; e.target.value = ''
            if (!f) return
            setBot(tr('Photo padh rahi hoon…', 'Reading the photo…')); setPhase('thinking')
            try { const { text } = await api.scan(await shrink(f)); setPhase('idle'); void start(text) } catch (x) { setPhase('idle'); setBot((x as Error).message) }
          }} /></label>
        {bot && <p className="font-display text-xl font-bold leading-snug text-navy md:text-2xl" aria-live="polite">{bot}</p>}
        {heard && <p className="max-w-[540px] text-xl font-medium leading-snug text-muted md:text-2xl">“{heard}”</p>}
      </>}

      {confirming && g && (
        <div className="flex w-full max-w-[520px] flex-col gap-5 text-left">
          <div className="flex flex-col gap-1.5"><div className="eyebrow">{tr('Aapne kaha', 'You said')}</div><div className="text-lg font-medium leading-snug md:text-[22px]">“{heard}”</div></div>
          {bot && <p className="font-display text-lg font-bold text-navy" aria-live="polite">{bot}</p>}
          <div className="card flex flex-col gap-4 p-4 md:p-6">
            {preview.duplicate && <div className="rounded bg-gold/30 px-3 py-1.5 text-sm text-navy">⚠️ {tr('Shayad duplicate: yahi entry abhi kuch minute pehle bhi hui', 'Possible duplicate: the same entry was made a few minutes ago')}</div>}
            {preview.risk && <div className="rounded bg-due-soft px-3 py-1.5 text-sm text-due">🚩 {preview.risk}</div>}
            <div className="flex items-center justify-between gap-3">
              <span className={`tag ${g.cls}`}>{g.tag}</span>
              <span className="font-mono text-sm font-medium text-muted">{tr('Aaj · abhi', 'Today · now')}</span>
            </div>
            <div className={`font-mono text-[44px] font-bold leading-none tracking-[-0.02em] md:text-[56px] ${g.text}`}>{g.sign}{rs(preview.amount!)}</div>
            <dl className="flex flex-col border-t-2 border-ink">
              <div className="flex justify-between border-b border-line py-3"><dt className="text-muted">{tr('Grahak', 'Customer')}</dt><dd className="font-semibold">{preview.customer?.name ?? preview.name}{preview.status === 'new_customer' && <span className="tag ml-2 bg-mist text-navy">{tr('NAYA', 'NEW')}</span>}</dd></div>
              {preview.customer && <div className="flex justify-between border-b border-line py-3"><dt className="text-muted">{tr('Baaki', 'Due')}</dt><dd className="font-mono">{rs(preview.customer.balance)} → <b>{rs(preview.new_balance!)}</b></dd></div>}
              <div className="flex justify-between pt-3"><dt className="text-muted">{tr('Note', 'Note')}</dt><dd>{preview.items || '—'}</dd></div>
            </dl>
          </div>
          <div className="flex flex-col-reverse gap-3 md:flex-row">
            <button onClick={() => reply('nahi')} className="btn-line h-[52px] md:h-11">{tr('Dobara bolo', 'Say again')}</button>
            <button onClick={() => reply('haan')} className="btn-red h-[52px] flex-1 md:h-11">{tr('Haan, save karo', 'Yes, save')}</button>
          </div>
        </div>
      )}

      {preview?.status === 'bill' && preview.lines && (
        <div className="card w-full p-4 text-left">
          <ul>{preview.lines.map((l) => (
            <li key={l.item_id} className="flex items-center justify-between gap-3 border-b border-line py-2.5">
              <span><b>{l.name}</b> <span className="text-sm text-muted">{l.qty} {l.unit} × {rs(l.price)}</span>{l.qty > l.stock && <span className="tag ml-2 bg-gold/30 text-[10px] text-navy">{tr('STOCK KAM', 'LOW STOCK')}</span>}</span>
              <span className="font-mono font-semibold">{rs(l.amount)}</span>
            </li>))}</ul>
          <div className="flex justify-between border-t-2 border-ink pt-3 font-display text-xl font-extrabold"><span>{tr('Kul', 'Total')}</span><span className="font-mono">{rs(preview.total!)}</span></div>
          {preview.customer && <p className={`mt-2 text-sm ${preview.customer.balance > 0 ? 'text-due' : 'text-got'}`}>{preview.customer.name}: {preview.customer.balance > 0 ? tr(`${rs(preview.customer.balance)} pehle se baaki`, `${rs(preview.customer.balance)} already due`) : preview.customer.balance < 0 ? tr(`${rs(preview.customer.balance)} advance jama`, `${rs(preview.customer.balance)} paid in advance`) : tr('koi baaki nahi', 'nothing due')}</p>}
          <div className="mt-4 flex gap-3">
            <button onClick={() => reply('cancel')} className="btn-line">{tr('Radd', 'Cancel')}</button>
            <button onClick={() => reply('udhaar')} className="btn-line flex-1">{tr('Udhaar', 'Credit')}</button>
            <button onClick={() => reply('cash')} className="btn-red flex-1">{tr('Cash', 'Cash')}</button>
          </div>
        </div>
      )}
      {preview?.status === 'expense' && (
        <div className="card w-full p-4 text-left">
          <div className="eyebrow mb-1">{tr('Kharcha', 'Expenses')}</div>
          <ul>{preview.expenses!.map((e, i) => (
            <li key={i} className="flex items-center justify-between gap-3 border-b border-line py-2.5">
              <span><b className="capitalize">{e.label}</b> <span className="tag ml-1 bg-mist text-[10px] text-navy">{e.category}</span></span>
              <span className="font-mono font-semibold text-due">−{rs(e.amount)}</span>
            </li>))}</ul>
          <div className="flex justify-between pt-3 font-display text-lg font-extrabold"><span>{tr('Kul', 'Total')}</span><span className="font-mono">{rs(preview.amount!)}</span></div>
          <div className="mt-4 flex gap-3">
            <button onClick={() => reply('nahi')} className="btn-line">{tr('Nahi', 'No')}</button>
            <button onClick={() => reply('haan')} className="btn-red flex-1">{tr('Haan, likh do', 'Yes, save')}</button>
          </div>
        </div>
      )}
      {preview?.status === 'ambiguous' && (
        <div className="grid w-full gap-2 sm:grid-cols-2">
          {preview.matches!.map((m) => (
            <button key={m.id} onClick={() => reply(`#${m.id}`)} className="card flex items-center gap-3 px-4 py-3 text-left hover:bg-mist">
              <span className="grid size-10 place-items-center rounded-full bg-mist font-display text-sm font-extrabold text-navy">{initials(m.name)}</span>
              <span><span className="block font-semibold">{m.name}</span><span className="font-mono text-sm text-muted">{tr('Baaki', 'Due')} {rs(m.balance)}</span></span>
            </button>
          ))}
        </div>
      )}
      {preview?.status === 'multi' && (
        <div className="card w-full p-4 text-left">
          <ul>{preview.entries!.map((e, i) => { const t = tagOf(e.intent === 'CREDIT', tr); return (
            <li key={i} className="flex items-center justify-between gap-3 border-b border-line py-3 last:border-0">
              <div className="min-w-0"><div className="truncate font-semibold">{e.customer.name}</div>
                <div className="text-sm text-muted">{e.items ? `${e.items} · ` : ''}{tr('baaki', 'due')} → <span className="font-mono">{rs(e.new_balance)}</span></div></div>
              <div className="flex flex-col items-end gap-1"><span className={`font-mono font-semibold ${t.text}`}>{t.sign}{rs(e.amount)}</span><span className={`tag text-[10px] ${t.cls}`}>{t.tag}</span></div>
            </li>) })}</ul>
          <div className="mt-4 flex gap-3">
            <button onClick={() => reply('nahi')} className="btn-line">{tr('Nahi', 'No')}</button>
            <button onClick={() => reply('haan')} className="btn-red flex-1">{tr('Haan, sab save karo', 'Yes, save all')}</button>
          </div>
        </div>
      )}
      {todo && todo.length > 0 && (
        <ol className="card w-full list-decimal space-y-1 p-4 pl-9 text-left">{todo.map((x, i) => <li key={i}>{x}</li>)}</ol>
      )}
      {link && <a href={link.href} target="_blank" rel="noreferrer" className="flex h-12 w-full items-center justify-center rounded-xl bg-got font-display font-bold text-white no-underline">💬 {link.label}</a>}
      {saved && (
        <button onClick={() => openCustomer(saved.id)} className="card flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-mist">
          <span><b>{saved.name}</b> · {tr('total baaki', 'total due')} <span className="font-mono font-semibold text-due">{rs(saved.balance)}</span></span>
          <span className="font-display font-bold text-navy underline">{tr('Khata dekho', 'View account')}</span>
        </button>
      )}
      {queue.length > 0 && (
        <div className="card w-full p-3 text-left">
          <div className="eyebrow mb-2">{tr('Offline mein boli gayi entries', 'Entries spoken while offline')} ({queue.length})</div>
          {queue.map((q, i) => (
            <button key={i} disabled={busy} onClick={() => { setQueue((x) => x.filter((_, j) => j !== i)); start(q) }} className="mb-1 block w-full truncate rounded-lg border border-line px-3 py-2 text-left text-sm hover:bg-mist">▶ {q}</button>
          ))}
        </div>
      )}
      {!micOk && (
        <div className="w-full rounded-xl border border-gold bg-gold/15 p-3 text-left text-sm">
          {canListen
            ? <>🎤 {tr('Microphone blocked. Chrome address bar mein 🔒 icon →', 'Microphone blocked. In the Chrome address bar tap the 🔒 icon →')} <b>Microphone → Allow</b> {tr('karke page reload kariye. Tab tak neeche ke sample ya typing se chalaiye.', 'and reload the page. Until then use the samples or typing below.')}</>
            : <>{tr('Yeh browser voice input support nahi karta. Chrome use kariye, ya neeche ke sample / typing se chalaiye.', "This browser doesn't support voice input. Use Chrome, or the samples / typing below.")}</>}
        </div>
      )}

      <div className="flex w-full flex-wrap items-center justify-center gap-2">
        {shopOpen && <button disabled={busy} onClick={() => start(tr('kya bhool raha hoon', 'what am I forgetting'))} className="chip border-navy text-navy hover:bg-mist disabled:opacity-50">🤔 {tr('Kya bhool raha hoon?', 'What am I forgetting?')}</button>}
        {micOk && <label className="chip flex cursor-pointer items-center gap-2 border-line bg-white text-navy">
          <input type="checkbox" checked={handsFree} onChange={(e) => setHandsFree(e.target.checked)} className="size-4 accent-[#202C43]" />
          Hands-free “Bol Khata”{handsFree && phase === 'idle' ? tr(' · sun rahi hoon', ' · listening') : ''}
        </label>}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); if (typed.trim()) { reply(typed.trim()); setTyped('') } }} className="flex h-12 w-full items-center gap-2 rounded-[10px] border border-line bg-white pl-3.5 pr-1.5">
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={tr('Ya yahan likhiye…', 'Or type here…')} aria-label={tr('Entry likhiye', 'Type a transaction')} className="min-w-0 flex-1 bg-transparent outline-none" />
        <button className="h-9 rounded-lg bg-navy px-4 font-display text-sm font-bold text-white">{tr('Bhejo', 'Send')}</button>
      </form>
      {!busy && !confirming && (
        <div className="flex w-full flex-col items-center gap-3">
          <div className="eyebrow">{tr('Aise bolke dekho', 'Try saying')}</div>
          <div className="flex flex-col items-stretch gap-2 self-stretch md:flex-row md:flex-wrap md:justify-center md:self-auto">
            {(lang === 'en' ? SAMPLES_EN : SAMPLES).map((s) => <button key={s} onClick={() => start(s)} className="min-h-11 rounded-xl border border-line bg-white px-4 py-2 text-left text-[15px] hover:bg-mist">“{s}”</button>)}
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

function Customers({ tick, open, onCreated, total, onStart }: { tick: number; open: (id: number) => void; onCreated: () => void; total?: number; onStart: () => void }) {
  const tr = useT()
  const [q, setQ] = useState('')
  const [list, setList] = useState<Customer[]>([])
  const [adding, setAdding] = useState(false)
  const [f, setF] = useState<'all' | 'due' | 'clear'>('all')
  const [fetched, setFetched] = useState(false)
  useEffect(() => { const t = setTimeout(() => api.customers(q).then((l) => { setList(l); setFetched(true) }), 200); return () => clearTimeout(t) }, [q, tick])
  const rows = list.filter((c) => f === 'all' || (f === 'due' ? c.balance > 0 : c.balance <= 0))
  if (fetched && !list.length && !q && !adding) return (
    <div><EmptyState art="people" onStart={onStart} title={tr('Abhi koi grahak nahi', 'No customers yet')}
      sub={tr('Pehli entry boliye, grahak apne aap ban jayega. Ya haath se naya grahak jodiye.', 'Speak your first entry and the customer is created for you. Or add one by hand.')} />
      <div className="-mt-6 flex justify-center"><button onClick={() => setAdding(true)} className="btn-line">{tr('+ Naya grahak', '+ New customer')}</button></div></div>
  )
  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3 md:gap-4">
        <label className="flex h-12 w-full items-center gap-2.5 rounded-[10px] border border-line bg-white px-3.5 md:w-[380px]">
          <Icon n="search" className="size-[18px] flex-none text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr('Grahak ka naam', 'Customer name')} aria-label={tr('Grahak dhundho', 'Search customers')} className="min-w-0 flex-1 bg-transparent outline-none" />
        </label>
        <div className="flex flex-wrap gap-2">
          <Chips value={f} set={setF} opts={[['all', tr('Sab', 'All')], ['due', tr('Baaki', 'Due')], ['clear', tr('Clear', 'Clear')]]} />
          <button onClick={() => setAdding(!adding)} className="chip border-due bg-due text-white">{tr('+ Naya grahak', '+ New customer')}</button>
        </div>
      </div>
      {adding && <AddCustomer done={() => { setAdding(false); onCreated() }} />}
      <div>
        <div className="eyebrow hidden grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)_180px] gap-4 border-b-2 border-ink pb-2.5 tracking-[0.12em] md:grid">
          <div>{tr('Grahak', 'Customer')}</div><div>{tr('Phone', 'Phone')}</div><div>{tr('Last entry', 'Last entry')}</div><div className="text-right">{tr('Hisaab', 'Balance')}</div>
        </div>
        <ul className="border-t-2 border-ink md:border-t-0">
          {rows.map((c) => {
            const due = c.balance > 0
            const tg = due ? { tag: tr('BAAKI', 'DUE'), cls: 'bg-due-soft text-due', text: 'text-due' } : c.balance < 0 ? { tag: tr('ADVANCE', 'ADVANCE'), cls: 'bg-got-soft text-got', text: 'text-got' } : { tag: tr('CLEAR', 'CLEAR'), cls: 'bg-mist text-navy', text: 'text-navy' }
            return (
              <li key={c.id}>
                <button onClick={() => open(c.id)} className="grid min-h-16 w-full grid-cols-[40px_minmax(0,1fr)_auto] items-center gap-3 border-b border-line text-left hover:bg-white/60 md:grid-cols-[minmax(0,2fr)_minmax(0,1.2fr)_minmax(0,1fr)_180px] md:gap-4">
                  <div className="flex items-center gap-3">
                    <span className="grid size-10 flex-none place-items-center rounded-full bg-mist font-display text-sm font-extrabold text-navy">{initials(c.name)}</span>
                    <span className="hidden truncate text-[17px] font-semibold md:block">{c.name}</span>
                  </div>
                  <div className="min-w-0 md:hidden"><div className="truncate font-semibold">{c.name}</div><div className="text-[13px] text-muted">{c.last_activity ? when(c.last_activity) : tr('Abhi koi entry nahi', 'No entries yet')}</div></div>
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
          {!rows.length && <li className="p-6 text-center text-muted">{tr('Koi grahak nahi mila', 'No customers found')}</li>}
        </ul>
        {total !== undefined && (
          <div className="-mt-px flex justify-between gap-4 border-t-2 border-ink pt-3.5">
            <div className="eyebrow tracking-[0.12em]">{tr('Total due', 'Total due')}</div>
            <div className="font-mono text-[19px] font-bold text-navy">{rs(total)}</div>
          </div>
        )}
      </div>
    </div>
  )
}

function AddCustomer({ done }: { done: () => void }) {
  const tr = useT()
  const [f, setF] = useState({ name: '', phone: '', opening_balance: '' })
  const [err, setErr] = useState('')
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    api.createCustomer({ name: f.name, phone: f.phone || undefined, opening_balance: Number(f.opening_balance || 0) }).then(done).catch((e) => setErr(e.message))
  }
  const cls = 'h-11 rounded-[10px] border border-line bg-white px-3 outline-none focus:border-navy'
  return (
    <form onSubmit={submit} className="card grid gap-2 p-4 sm:grid-cols-4">
      <input required className={cls} placeholder={tr('Naam', 'Name')} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
      <input className={cls} placeholder={tr('Phone (optional)', 'Phone (optional)')} inputMode="tel" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} />
      <input className={cls} placeholder={tr('Purana baaki ₹', 'Opening due ₹')} type="number" min="0" step="any" value={f.opening_balance} onChange={(e) => setF({ ...f, opening_balance: e.target.value })} />
      <button className="btn-red">{tr('Save karo', 'Save')}</button>
      {err && <p className="text-sm text-due sm:col-span-4">{err}</p>}
    </form>
  )
}

const RELATIONS: [string, string][] = [['Regular', 'Regular'], ['Padosi', 'Neighbour'], ['Rishtedaar', 'Relative'], ['Dost', 'Friend'], ['Dukaandaar', 'Shopkeeper']]

function EditCustomer({ c, done }: { c: Customer; done: (updated?: Customer) => void }) {
  const tr = useT()
  const [f, setF] = useState({ name: c.name, title: c.title ?? '', phone: c.phone ?? '', relation: c.relation ?? '' })
  const [err, setErr] = useState('')
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value })
  const submit = (e: React.FormEvent) => { e.preventDefault(); api.editCustomer(c.id, f).then(done).catch((x) => setErr(x.message)) }
  const cls = 'h-11 w-full rounded-[10px] border border-line bg-white px-3 text-[16px] text-ink outline-none focus:border-navy'
  return (
    <form onSubmit={submit} className="card grid gap-3 p-4 sm:grid-cols-2 md:p-6">
      <label className="grid gap-1 text-sm text-muted">{tr('Naam', 'Name')}<input required maxLength={80} className={cls} value={f.name} onChange={set('name')} /></label>
      <label className="grid gap-1 text-sm text-muted">{tr('Title (ji, bhaiya, aunty)', 'Title (Mr, Mrs, uncle)')}<input maxLength={30} className={cls} value={f.title} onChange={set('title')} /></label>
      <label className="grid gap-1 text-sm text-muted">{tr('Phone', 'Phone')}<input inputMode="tel" maxLength={20} className={cls} value={f.phone} onChange={set('phone')} /></label>
      <label className="grid gap-1 text-sm text-muted">{tr('Rishta', 'Relation')}<input list="relations" maxLength={40} className={cls} value={f.relation} onChange={set('relation')} placeholder={tr('Padosi, rishtedaar…', 'Neighbour, relative…')} />
        <datalist id="relations">{RELATIONS.map(([h, e]) => <option key={h} value={tr(h, e)} />)}</datalist></label>
      {err && <p role="alert" className="text-sm text-due sm:col-span-2">{err}</p>}
      <div className="flex gap-2 sm:col-span-2">
        <button type="button" onClick={() => done()} className="btn-line">{tr('Radd karo', 'Cancel')}</button>
        <button className="btn-red flex-1">{tr('Save karo', 'Save')}</button>
      </div>
    </form>
  )
}

function CustomerDetail({ id, tick, back, onStart, onSaved }: { id: number; tick: number; back: () => void; onStart: () => void; onSaved: () => void }) {
  const tr = useT()
  const [editing, setEditing] = useState(false)
  const [c, setC] = useState<(Customer & { transactions: Tx[] }) | null>(null)
  const [remindLink, setRemindLink] = useState('')
  useEffect(() => { api.customer(id).then(setC); api.remind(id).then((r) => setRemindLink(r.link)).catch(() => {}) }, [id, tick])
  if (!c) return <p className="text-muted">{tr('Loading…', 'Loading…')}</p>
  const credit = c.transactions.filter((t) => t.type === 'CREDIT').reduce((s, t) => s + t.amount, 0)
  const paid = c.transactions.filter((t) => t.type === 'PAYMENT').reduce((s, t) => s + t.amount, 0)
  return (
    <div className="flex flex-col gap-6">
      <button onClick={back} className="self-start font-display font-bold text-navy underline">{tr('← Saare grahak', '← All customers')}</button>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <span className="grid size-16 place-items-center rounded-full bg-navy font-display text-2xl font-black tracking-[-0.04em] text-gold">{initials(c.name)}</span>
          <div><h2 className="font-display text-[26px] font-bold tracking-[-0.02em] text-navy">{c.name}{c.title && <span className="ml-2 text-lg font-semibold text-muted">{c.title}</span>}</h2>
            <p className="text-muted">{[c.phone && <span key="p" className="font-mono">{c.phone}</span>, c.relation && <span key="r" className="tag ml-2 bg-mist text-navy">{c.relation}</span>]}</p></div>
          <button onClick={() => setEditing(!editing)} className="btn-line h-10 px-3 text-sm">✏️ {tr('Badlo', 'Edit')}</button>
        </div>
        {c.balance > 0 && remindLink && <a href={remindLink} target="_blank" rel="noreferrer" className="flex h-11 items-center rounded-xl bg-got px-5 font-display font-bold text-white no-underline">💬 {tr('WhatsApp reminder bhejo', 'Send WhatsApp reminder')}</a>}
      </div>
      {editing && <EditCustomer c={c} done={(u) => { setEditing(false); if (u) { setC({ ...c, ...u }); onSaved() } }} />}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-6">
        <Stat label={tr('Purana baaki', 'Opening due')} value={rs(c.opening_balance)} />
        <Stat label={tr('Udhaar diya', 'Credit given')} value={rs(credit)} kind="due" />
        <Stat label={tr('Payment mila', 'Payment received')} value={rs(paid)} kind="got" />
        <Stat label={tr('Abhi baaki', 'Due now')} value={rs(c.balance)} kind="gold" />
      </div>
      <section>
        <SectionHead title={tr('Khata', 'Account')} />
        <ul>{c.transactions.map((t) => <TxRow key={t.id} t={t} showName={false} />)}</ul>
        {!c.transactions.length && <EmptyState small art="book" onStart={onStart} title={tr(`${c.name} ka khata khaali hai`, `${c.name}'s account is empty`)} sub={tr('Pehla udhaar ya payment boliye.', 'Speak the first credit or payment.')} />}
      </section>
    </div>
  )
}

function Stock({ lang }: { lang: Lang }) {
  const tr = useT()
  const [list, setList] = useState<Item[]>([])
  const [cat, setCat] = useState<{ shop_type: string | null; items: Suggest[] } | null>(null)
  const [qty, setQty] = useState<Record<string, string>>({})
  const [said, setSaid] = useState('')
  const [msg, setMsg] = useState('')
  const [mic, setMic] = useState(false)
  const loadCat = () => api.catalog().then(setCat)
  useEffect(() => { void loadCat() }, [])
  const addStock = async (b: { text?: string; lines?: { name: string; qty: number }[] }) => {
    setMsg('')
    try { const r = await api.addStock(b); setList(r.items); setQty({}); setSaid(''); setMsg(r.say); void speak(r.say, lang); void loadCat() } catch (x) { setMsg((x as Error).message) }
  }
  const talkStock = async () => {
    setMic(true); setSaid('')
    try { const t = await listen(lang, setSaid, () => {}, 0); if (t) await addStock({ text: t }) } catch { setMsg(tr('Mic nahi chala. Neeche likh dijiye.', "Mic didn't work. Type below instead.")) }
    setMic(false)
  }
  const typed = Object.entries(qty).filter(([, v]) => +v > 0).map(([name, v]) => ({ name, qty: +v }))
  const blank = { name: '', aliases: '', unit: 'pc' as Item['unit'], price: '', stock: '' }
  const [f, setF] = useState(blank)
  const [edit, setEdit] = useState<number | undefined>()
  const [err, setErr] = useState('')
  const load = () => api.items().then(setList)
  useEffect(() => { void load() }, [])
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr('')
    try { await api.saveItem({ ...f, price: +f.price, stock: +f.stock || 0 }, edit); setF(blank); setEdit(undefined); void load() } catch (x) { setErr((x as Error).message) }
  }
  const pick = (i: Item) => { setEdit(i.id); setF({ name: i.name, aliases: i.aliases || '', unit: i.unit, price: String(i.price), stock: String(i.stock) }) }
  const cls = 'h-11 w-full rounded-[10px] border border-line bg-white px-3 text-[16px] outline-none focus:border-navy'
  const units: [Item['unit'], string][] = [['pc', tr('piece', 'piece')], ['packet', 'packet'], ['kg', 'kilo'], ['litre', 'litre'], ['dozen', tr('darjan', 'dozen')]]
  return (
    <div className="flex flex-col gap-5">
      {cat && !cat.shop_type && (
        <div className="card p-4">
          <div className="mb-2 font-display font-bold text-navy">{tr('Aapki dukaan kis cheez ki hai? Uske hisaab se saaman ki list dikhayenge.', "What kind of shop is it? We'll show a ready item list for it.")}</div>
          <div className="flex flex-wrap gap-2">{SHOP_TYPES.map(([id, h, e]) => <button key={id} onClick={async () => { await api.setShopType(id); void loadCat() }} className="btn-line">{tr(h, e)}</button>)}</div>
        </div>
      )}
      {(cat?.items.length || 0) > 0 && (
        <div className="card p-4">
          <div className="font-display text-lg font-bold text-navy">{tr('Aapki dukaan ka saaman', 'Items for your shop')}</div>
          <p className="mb-3 text-sm text-muted">{tr('Bas maatra boliye, jaise "aloo 20 kilo, maggi 48". Ya neeche likhiye.', 'Just say the quantities, like "potatoes 20 kilo, Maggi 48". Or type them below.')}</p>
          <button onClick={talkStock} disabled={mic} className="btn-red mb-2 flex h-12 w-full items-center justify-center gap-2"><Icon n="talk" className="size-5" />{mic ? tr('Sun rahi hoon…', 'Listening…') : tr('Bolke stock jodo', 'Speak the stock')}</button>
          {said && <p className="mb-2 text-center text-muted">“{said}”</p>}
          <ul className="max-h-[50vh] overflow-y-auto">{cat!.items.map((s) => (
            <li key={s.name} className="flex items-center justify-between gap-3 border-b border-line py-2">
              <span><b>{s.name}</b> <span className="text-sm text-muted">{rs(s.price)}/{s.unit}</span></span>
              <input inputMode="decimal" type="number" min={0} step="any" aria-label={`${s.name} ${tr('maatra', 'quantity')}`} placeholder={s.unit}
                className="h-10 w-24 rounded-[10px] border border-line bg-white px-2 text-right" value={qty[s.name] || ''} onChange={(e) => setQty({ ...qty, [s.name]: e.target.value })} />
            </li>))}</ul>
          {typed.length > 0 && <button onClick={() => addStock({ lines: typed })} className="btn-red mt-3 h-11 w-full">{tr(`${typed.length} saaman stock mein jodo`, `Add ${typed.length} items to stock`)}</button>}
          <p className="mt-2 text-xs text-muted">{tr('Daam andaaze se hain, jodne ke baad badal sakte hain.', 'Prices are rough guesses; edit them after adding.')}</p>
        </div>
      )}
      {msg && <p role="status" className="rounded-xl bg-mist p-3 text-navy">{msg}</p>}
      <form onSubmit={submit} className="card grid gap-3 p-4 sm:grid-cols-2">
        <label className="grid gap-1 text-sm text-muted">{tr('Saaman ka naam', 'Item name')}<input required maxLength={60} className={cls} placeholder="Aloo" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
        <label className="grid gap-1 text-sm text-muted">{tr('Dusre naam (optional)', 'Other names (optional)')}<input maxLength={200} className={cls} placeholder="aalu, potato" value={f.aliases} onChange={(e) => setF({ ...f, aliases: e.target.value })} /></label>
        <label className="grid gap-1 text-sm text-muted">{tr('Kis hisaab se', 'Sold by')}<select className={cls} value={f.unit} onChange={(e) => setF({ ...f, unit: e.target.value as Item['unit'] })}>{units.map(([u, l]) => <option key={u} value={u}>{l}</option>)}</select></label>
        <label className="grid gap-1 text-sm text-muted">{tr('Daam (₹ per unit)', 'Price (₹ per unit)')}<input required inputMode="decimal" type="number" min={0} step="any" className={cls} value={f.price} onChange={(e) => setF({ ...f, price: e.target.value })} /></label>
        <label className="grid gap-1 text-sm text-muted">{tr('Stock kitna hai', 'Stock in hand')}<input inputMode="decimal" type="number" step="any" className={cls} value={f.stock} onChange={(e) => setF({ ...f, stock: e.target.value })} /></label>
        <div className="flex items-end gap-2">
          {edit && <button type="button" onClick={() => { setEdit(undefined); setF(blank) }} className="btn-line h-11">{tr('Chhodo', 'Cancel')}</button>}
          <button className="btn-red h-11 flex-1">{edit ? tr('Badlo', 'Update') : tr('Jodo', 'Add item')}</button>
        </div>
        {err && <p role="alert" className="text-sm text-due sm:col-span-2">{err}</p>}
      </form>
      <ul>{list.map((i) => (
        <li key={i.id} className="flex items-center justify-between gap-3 border-b border-line py-3">
          <button onClick={() => pick(i)} className="min-w-0 text-left">
            <b>{i.name}</b> <span className="text-sm text-muted">{rs(i.price)}/{i.unit}</span>
            {i.aliases && <span className="block truncate text-xs text-muted">{i.aliases}</span>}
          </button>
          <span className="flex items-center gap-3">
            <span className={`font-mono text-sm font-semibold ${i.stock <= 0 ? 'text-due' : i.stock < 5 ? 'text-navy' : 'text-got'}`}>{i.stock <= 0 ? tr('Khatam', 'Out') : `${i.stock} ${i.unit}`}</span>
            <button onClick={async () => { if (confirm(tr(`${i.name} hatayein?`, `Remove ${i.name}?`))) { await api.deleteItem(i.id); void load() } }} aria-label={tr('Hatao', 'Remove')} className="text-muted hover:text-due">✕</button>
          </span>
        </li>))}</ul>
      {!list.length && <p className="py-6 text-center text-muted">{tr('Dukaan ka saaman jodiye. Phir bolke bill banaiye: "ek kilo aloo, do maggi".', 'Add your shop items. Then make bills by voice: "one kilo potatoes, two Maggi".')}</p>}
    </div>
  )
}

function Transactions({ tick, onStart }: { tick: number; onStart: () => void }) {
  const tr = useT()
  const [list, setList] = useState<Tx[]>([])
  const [f, setF] = useState<'all' | 'CREDIT' | 'PAYMENT'>('all')
  useEffect(() => { api.transactions().then(setList) }, [tick])
  const day = (iso: string) => when(iso).split(', ')[0]
  const rows = list.filter((t) => f === 'all' || t.type === f)
  return (
    <div className="flex flex-col gap-4">
      <Chips value={f} set={setF} opts={[['all', tr('Sab', 'All')], ['CREDIT', tr('Udhaar', 'Credit')], ['PAYMENT', tr('Jama', 'Paid')]]} />
      <ul>
        {rows.map((t, i) => (
          <li key={t.id} className="list-none">
            {(i === 0 || day(rows[i - 1].created_at) !== day(t.created_at)) &&
              <div className="border-b-2 border-ink pb-1.5 pt-4 font-display text-base font-bold tracking-[-0.02em] text-navy md:pb-2.5 md:pt-5 md:text-[19px]">{day(t.created_at)}</div>}
            <ul><TxRow t={t} clock /></ul>
          </li>
        ))}
      </ul>
      {!rows.length && (list.length ? <p className="py-6 text-center text-muted">{tr('Koi entry nahi', 'No entries')}</p>
        : <EmptyState art="receipt" onStart={onStart} title={tr('Abhi koi hisaab nahi', 'No transactions yet')} sub={tr('Har udhaar aur payment yahan din ke hisaab se dikhega.', 'Every credit and payment will show here, day by day.')} />)}
    </div>
  )
}

function Settings({ me, logout, lang, setLang, shopOpen, busy, onClose }: { me: Shop | null; logout: () => void; lang: Lang; setLang: (l: Lang) => void; shopOpen: boolean | null; busy: boolean; onClose: () => void }) {
  const tr = useT()
  return (
    <div className="grid items-start gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,1.3fr)] md:gap-6">
      <div className="flex flex-col gap-4">
        <section className="card flex items-center justify-between gap-3 p-4 md:p-6">
          <div className="min-w-0"><h2 className="truncate font-display text-[19px] font-semibold text-navy">{me?.name ?? '…'}</h2>
            <p className="text-[15px] text-muted">{me?.owner ? `${me.owner} · ` : ''}{me?.phone}</p></div>
          <button onClick={logout} className="btn-line flex-none">{tr('Logout', 'Log out')}</button>
        </section>
        <section className="card flex flex-col gap-4 p-4 md:p-6">
          <div><h2 className="font-display text-[19px] font-semibold text-navy">{tr('Bhasha', 'Language')}</h2><p className="text-[15px] text-muted">{tr('App ka har shabd aur awaaz isi bhasha mein', 'Every word in the app, and the voice, in this language')}</p></div>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(LANGS) as Lang[]).map((k) => (
              <button key={k} onClick={() => setLang(k)} aria-pressed={lang === k} className={`chip h-11 px-[18px] text-[15px] ${lang === k ? 'border-navy bg-navy text-white' : 'border-line bg-white text-navy'}`}>{LANGS[k].label}</button>
            ))}
          </div>
        </section>
        {shopOpen && <div className="md:hidden"><button disabled={busy} onClick={onClose} className="btn-line"><Icon n="power" />{tr('Dukaan band karo', 'Close shop')}</button></div>}
      </div>
      <VoiceLock lang={lang} />
    </div>
  )
}

const ENROLL_HI = 'Main is dukaan ka maalik hoon, aur BolKhata mein sirf meri awaaz se entry hogi'

function VoiceLock({ lang }: { lang: Lang }) {
  const tr = useT()
  const ENROLL_LINE = tr(ENROLL_HI, 'I am the owner of this shop, and BolKhata will take entries only in my voice')
  const [prof, setProf] = useState(VP.loadProfile())
  const [prints, setPrints] = useState<VP.Print[]>([])
  const [rec, setRec] = useState(false)
  const [msg, setMsg] = useState('')
  /** Record one utterance and return its voiceprint. */
  const record = async () => {
    setRec(true); setMsg(tr('Boliye…', 'Speak…'))
    const stop = VP.capture()
    try { await listen(lang, (t) => setMsg(`🗣️ ${t}`), () => {}) } catch { /* mic error */ }
    setRec(false)
    return stop()
  }
  const addSample = async () => {
    const p = await record()
    if (!p) return setMsg(tr('Awaaz kam aayi. Thoda lamba aur saaf boliye.', 'Voice too faint. Speak a bit longer and clearer.'))
    const next = [...prints, p]
    setPrints(next)
    if (next.length >= 3) { const pr = VP.enroll(next); VP.saveProfile(pr); setProf(pr); setPrints([]); setMsg(tr('✅ Voice lock on. Ab sirf aapki awaaz se entry hogi.', '✅ Voice lock on. Only your voice can make entries now.')) }
    else setMsg(tr(`Sample ${next.length}/3 ho gaya. Ek baar aur.`, `Sample ${next.length}/3 done. Once more.`))
  }
  const test = async () => {
    const p = await record()
    if (!p || !prof) return setMsg(tr('Awaaz kam aayi, dobara boliye.', 'Voice too faint, please speak again.'))
    const sc = VP.score(p, prof)
    setMsg(sc <= prof.threshold ? `✅ ${tr('Maalik ki awaaz', "Owner's voice")} (score ${sc.toFixed(2)} ≤ ${prof.threshold.toFixed(2)})` : `⛔ ${tr('Doosri awaaz', 'Different voice')} (score ${sc.toFixed(2)} > ${prof.threshold.toFixed(2)})`)
  }
  return (
    <section className="card flex flex-col gap-4 p-4 md:p-6">
      <div className="flex items-start justify-between gap-4">
        <div><h2 className="font-display text-[19px] font-semibold text-navy">{tr('Owner voice lock', 'Owner voice lock')}</h2>
          <p className="text-[15px] text-muted">{tr('Sirf maalik ki awaaz se entry', 'Entries only in the owner’s voice')} · {prof ? 'On' : 'Off'}</p></div>
        <span className={`relative h-8 w-14 flex-none rounded-full transition-colors ${prof ? 'bg-got' : 'bg-line'}`} aria-hidden>
          <span className={`absolute left-1 top-1 size-6 rounded-full bg-white transition-transform duration-200 ${prof ? 'translate-x-6' : ''}`} />
        </span>
      </div>
      <p className="text-[15px]">{tr('Teen baar yeh line boliye:', 'Say this line three times:')} <i>“{ENROLL_LINE}”</i></p>
      {!canListen && <p className="text-sm text-due">{tr('Is browser mein mic nahi chalta. Chrome use kariye.', 'The mic doesn\'t work in this browser. Use Chrome.')}</p>}
      <div className="flex flex-wrap gap-2">
        <button disabled={rec || !canListen} onClick={addSample} className="btn-red">{prof ? tr('Dobara record karo', 'Record again') : `${tr('Sample record karo', 'Record sample')} (${prints.length}/3)`}</button>
        {prof && <button disabled={rec} onClick={test} className="btn-line">{tr('Meri awaaz test karo', 'Test my voice')}</button>}
        {prof && <button disabled={rec} onClick={() => { VP.saveProfile(null); setProf(null); setMsg(tr('Voice lock band.', 'Voice lock off.')) }} className="btn-line">{tr('Lock band karo', 'Turn lock off')}</button>}
      </div>
      {msg && <p className="rounded-[10px] bg-mist px-3 py-2 text-sm text-navy">{msg}</p>}
      <p className="text-xs text-muted">{tr('Sirf is phone/browser par save hota hai. Yeh halka check hai: shor mein kabhi galat mana kar sakta hai, aur recording se dhokha ho sakta hai. Screen ke buttons aur typing lock se bahar hain (phone maalik ke paas hai).', 'Saved only on this phone/browser. It is a light check: in noise it may wrongly refuse, and a recording can fool it. On-screen buttons and typing are not locked (the phone stays with the owner).')}</p>
    </section>
  )
}

function Notes({ tick, onChange, onStart }: { tick: number; onChange: () => void; onStart: () => void }) {
  const tr = useT()
  const [d, setD] = useState<{ notes: Note[]; missed_report: string; forgot: string[] } | null>(null)
  const load = useCallback(() => { api.notes().then(setD) }, [])
  useEffect(load, [load, tick])
  if (!d) return <p className="text-muted">{tr('Loading…', 'Loading…')}</p>
  const open = d.notes.filter((n) => !n.done)
  const day = (iso: string | null) => (iso ? new Date(iso + 'T00:00').toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short' }) : tr('Kabhi bhi', 'Anytime'))
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 md:grid-cols-2 md:gap-6">
        <section className="rounded-xl bg-navy p-4 text-white md:p-6">
          <div className="eyebrow mb-3 !text-mist">{tr('Kya bhool raha hoon?', 'What am I forgetting?')}</div>
          {d.forgot.length ? <ol className="list-decimal space-y-1.5 pl-5 text-[17px]">{d.forgot.map((x, i) => <li key={i}>{x}</li>)}</ol> : <p className="text-mist">{tr('Sab theek hai, kuch pending nahi.', 'All good, nothing pending.')}</p>}
        </section>
        <section className="card p-4 md:p-6">
          <div className="eyebrow mb-3">{tr('Maal khatam · kya maanga gaya', 'Out of stock · what was asked for')}</div>
          <p className="text-[17px]">{d.missed_report}</p>
        </section>
      </div>
      <section>
        <SectionHead title={`${tr('Reminders', 'Reminders')} (${open.length})`} />
        <ul>
          {open.map((n) => (
            <li key={n.id} className="flex min-h-16 items-center justify-between gap-3 border-b border-line py-2">
              <div className="min-w-0">
                <div className="font-semibold">{n.kind === 'missed' ? tr(`${n.customer_name ?? 'Grahak'} ne ${n.item ?? 'maal'} maanga`, `${n.customer_name ?? 'A customer'} asked for ${n.item ?? 'an item'}`) : n.text}</div>
                <div className="text-sm text-muted"><span className={`tag mr-2 text-[10px] ${n.kind === 'missed' ? 'bg-gold/30 text-navy' : 'bg-mist text-navy'}`}>{n.kind === 'missed' ? tr('MAAL', 'STOCK') : tr('YAAD', 'REMINDER')}</span>{day(n.due)}{n.customer_name && n.kind === 'todo' ? ` · ${n.customer_name}` : ''}</div>
              </div>
              <button onClick={() => api.noteDone(n.id).then(() => { load(); onChange() })} className="btn-line h-10 flex-none px-3 text-sm">{tr('✓ Ho gaya', '✓ Done')}</button>
            </li>
          ))}
        </ul>
        {!open.length && <EmptyState small art="bell" onStart={onStart} title={tr('Koi reminder nahi', 'No reminders')} sub={tr('Boliye: “Kal Mohan ko paise dene hain”', 'Say: “Kal Mohan ko paise dene hain” (Hinglish works best for reminders)')} />}
      </section>
    </div>
  )
}
