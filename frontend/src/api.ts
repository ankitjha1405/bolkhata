export type Customer = { id: number; name: string; title: string | null; relation: string | null; phone: string | null; opening_balance: number; balance: number; created_at: string; last_activity: string | null; score?: number }
export type Tx = { id: number; customer_id: number; customer_name: string; type: 'CREDIT' | 'PAYMENT'; amount: number; description: string | null; created_at: string; spoken?: string | null }
export type Dashboard = { today_cash_sales?: number; today_credit: number; today_payments: number; total_outstanding: number; customer_count: number; recent: Tx[] }
export type Item = { id: number; name: string; unit: string; price: number; aliases: string | null }
export type BillLine = { name: string; qty: number; unit: string; price: number; total: number }
export type Preview = {
  bill?: BillLine[]; bill_total?: number
  unpriced?: { name: string; qty: number; unit: string }[] // items not on the price list: ask their price
  lang?: 'en' | 'hinglish'
  view?: boolean // 'Rahul ka khata dikhao': open that khata
  status: 'confirm' | 'new_customer' | 'ambiguous' | 'missing_amount' | 'missing_customer' | 'invalid_amount' | 'unclear' | 'unknown_customer' | 'missing_price' | 'answer' | 'multi' | 'remind' | 'remind_all' | 'missing_intent' | 'shop' | 'noted'
  intent: string; name: string | null; amount: number | null; say: string; heard: string; items?: string | null
  customer?: Customer; matches?: Customer[]; new_balance?: number; duplicate?: boolean; risk?: string | null; link?: string; action?: 'open' | 'close'
  cash_part?: number | null; channel?: 'whatsapp' | 'call'
  entries?: { customer: Customer | null; name: string; intent: 'CREDIT' | 'PAYMENT'; amount: number; items: string | null; new_balance: number }[]
}

export type Reminder = { channel: 'whatsapp' | 'call'; amount: number; created_at: string }
export type Shop = { id: number; name: string; owner: string | null; phone: string; auto_remind: boolean }
const TOKEN = 'bk_token'
export const auth = {
  token: () => { try { return localStorage.getItem(TOKEN) } catch { return null } },
  set: (t: string | null) => { try { if (t) localStorage.setItem(TOKEN, t); else localStorage.removeItem(TOKEN) } catch { /* private mode */ } },
}

/** Language of the current voice conversation (set from what the shopkeeper last spoke); null = app language. */
export const talk = { lang: null as 'en' | 'hinglish' | null }

async function call<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = body === undefined ? {} : { 'Content-Type': 'application/json' }
  const t = auth.token()
  if (t) headers.Authorization = `Bearer ${t}`
  try { if ((talk.lang ?? localStorage.getItem('lang')) === 'en') headers['X-Lang'] = 'en' } catch { /* private mode */ } // server replies in the app language
  const r = await fetch(`/api${path}`, body === undefined ? { headers } : { method: 'POST', headers, body: JSON.stringify(body) })
  if (r.status === 401 && t && !path.startsWith('/auth/')) { auth.set(null); location.reload() } // session expired: back to login
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail?.toString() || `Server error ${r.status}`)
  return r.json()
}

export const api = {
  otp: (email: string) => call<{ sent: boolean; dev_code?: string }>('/auth/otp', { email }),
  signup: (b: { shop_name: string; owner?: string; phone: string; pin: string; email: string; otp: string; demo?: boolean }) => call<{ token: string; shop: Shop }>('/auth/signup', b),
  demo: () => call<{ token: string; shop: Shop }>('/auth/demo', {}),
  login: (phone: string, pin: string) => call<{ token: string; shop: Shop }>('/auth/login', { phone, pin }),
  me: () => call<Shop>('/auth/me'),
  dashboard: () => call<Dashboard>('/dashboard'),
  customers: (q = '') => call<Customer[]>(`/customers${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  editTx: (id: number, b: { customer_id: number; type: 'CREDIT' | 'PAYMENT'; amount: number; description: string | null }) => call<Tx>(`/transactions/${id}`, b),
  deleteTx: (id: number) => call<{ ok: boolean }>(`/transactions/${id}/delete`, {}),
  customer: (id: number) => call<Customer & { transactions: Tx[]; reminders: Reminder[] }>(`/customers/${id}`),
  editCustomer: (id: number, b: { name: string; title: string; phone: string; relation: string }) => call<Customer>(`/customers/${id}`, b),
  createCustomer: (b: { name: string; phone?: string; opening_balance: number }) => call<Customer>('/customers', b),
  transactions: () => call<Tx[]>('/transactions'),
  preview: (text: string, customer_id?: number, alternatives: string[] = [], last_customer_id?: number, customer_name?: string) => call<Preview>('/transactions/preview', { text, customer_id, alternatives, last_customer_id, customer_name }),
  shop: () => call<{ open: boolean; day: { opened_at: string; closed_at: string | null } | null }>('/shop'),
  shopAction: (a: 'open' | 'close') => call<{ open: boolean; say: string }>(`/shop/${a}`, {}),
  save: (b: { customer_id?: number; new_customer_name?: string; type: string; amount: number; description?: string; request_id: string; cash_part?: number; spoken?: string }) =>
    call<{ customer: Customer; say: string; receipt_link: string }>('/transactions', b),
  alias: (heard: string, customer_id: number) => call('/aliases', { heard, customer_id }),
  sayItems: (text: string) => call<{ items: { name: string; price: number; unit: string; updated: boolean }[]; say: string }>('/inventory/say', { text }),
  items: () => call<Item[]>('/inventory'),
  addItem: (b: Omit<Item, 'id'>) => call<Item>('/inventory', b),
  editItem: (id: number, b: Omit<Item, 'id'>) => call<Item>(`/inventory/${id}`, b),
  deleteItem: (id: number) => call<{ ok: boolean }>(`/inventory/${id}/delete`, {}),
  remindSend: (id: number, channel: 'whatsapp' | 'call') => call<{ sent: boolean; say: string; link?: string }>(`/customers/${id}/remind`, { channel }),
  setAutoRemind: (on: boolean) => call<Shop>('/shop/auto-remind', { auto_remind: on }),
  runAutoRemind: () => call<{ call: number; whatsapp: number; say: string }>('/remind/auto', {}),
  remindAll: (channel: 'whatsapp' | 'call') => call<{ sent: number; say: string }>('/remind/all', { channel }),
  remind: (id: number) => call<{ link: string }>(`/customers/${id}/remind`),
  amount: (text: string) => call<{ amount: number | null }>('/amount', { text }),
  yesno: (text: string, old?: string) => call<{ answer: 'yes' | 'no' | null; switch?: string | null }>('/yesno', { text, old }),
}

export const rs = (n: number) => '₹' + Math.abs(n).toLocaleString('en-IN', { maximumFractionDigits: 2 })
export const when = (iso: string) => new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z').toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
