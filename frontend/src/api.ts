export type Customer = { id: number; name: string; title: string | null; relation: string | null; phone: string | null; opening_balance: number; balance: number; created_at: string; last_activity: string | null; score?: number }
export type Tx = { id: number; customer_id: number; customer_name: string; type: 'CREDIT' | 'PAYMENT'; amount: number; description: string | null; created_at: string }
export type Note = { id: number; kind: 'todo' | 'missed'; text: string; customer_id: number | null; customer_name: string | null; item: string | null; due: string | null; done: number; created_at: string }
export type Dashboard = { today_cash_sales?: number; today_expenses?: number; today_credit: number; today_payments: number; total_outstanding: number; customer_count: number; recent: Tx[] }
export type Preview = {
  status: 'confirm' | 'new_customer' | 'ambiguous' | 'missing_amount' | 'missing_customer' | 'invalid_amount' | 'unclear' | 'unknown_customer' | 'answer' | 'multi' | 'remind' | 'missing_intent' | 'shop' | 'noted' | 'missing_item' | 'bill' | 'bill_saved' | 'bill_cancelled' | 'expense'
  intent: string; name: string | null; amount: number | null; say: string; heard: string; items?: string | null
  customer?: Customer; matches?: Customer[]; new_balance?: number; duplicate?: boolean; risk?: string | null; link?: string; action?: 'open' | 'close'; todo?: string[]
  lines?: BillLine[]; total?: number; mode?: 'cash' | 'credit' | 'split' | null; cash_part?: number | null
  expenses?: { label: string; amount: number; category: string }[]
  entries?: { customer: Customer; intent: 'CREDIT' | 'PAYMENT'; amount: number; items: string | null; new_balance: number }[]
}

export type Item = { id: number; name: string; aliases: string | null; unit: 'kg' | 'litre' | 'pc' | 'packet' | 'dozen'; price: number; stock: number }
export type BillLine = { item_id: number; name: string; unit: string; qty: number; price: number; amount: number; stock: number }
export type Bill = { status: 'bill' | 'bill_saved' | 'bill_cancelled'; lines: BillLine[]; total: number; customer: Customer | null; mode: 'cash' | 'credit' | 'split' | null; cash_part?: number | null; say: string; receipt_link?: string }
export type Shop = { id: number; name: string; owner: string | null; phone: string; shop_type: string | null; staff: string | null; daily_customers: string | null }
export type Suggest = { name: string; unit: Item['unit']; price: number; aliases: string }
const TOKEN = 'bk_token'
export const auth = {
  token: () => { try { return localStorage.getItem(TOKEN) } catch { return null } },
  set: (t: string | null) => { try { if (t) localStorage.setItem(TOKEN, t); else localStorage.removeItem(TOKEN) } catch { /* private mode */ } },
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = body === undefined ? {} : { 'Content-Type': 'application/json' }
  const t = auth.token()
  if (t) headers.Authorization = `Bearer ${t}`
  try { if (localStorage.getItem('lang') === 'en') headers['X-Lang'] = 'en' } catch { /* private mode */ } // server replies in the app language
  const r = await fetch(`/api${path}`, body === undefined ? { headers } : { method: 'POST', headers, body: JSON.stringify(body) })
  if (r.status === 401 && t && !path.startsWith('/auth/')) { auth.set(null); location.reload() } // session expired: back to login
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail?.toString() || `Server error ${r.status}`)
  return r.json()
}

export const api = {
  otp: (email: string) => call<{ sent: boolean; dev_code?: string }>('/auth/otp', { email }),
  signup: (b: { shop_name: string; owner?: string; phone: string; pin: string; email: string; otp: string; demo?: boolean; shop_type?: string; staff?: string; daily_customers?: string }) => call<{ token: string; shop: Shop }>('/auth/signup', b),
  login: (phone: string, pin: string) => call<{ token: string; shop: Shop }>('/auth/login', { phone, pin }),
  me: () => call<Shop>('/auth/me'),
  dashboard: () => call<Dashboard>('/dashboard'),
  customers: (q = '') => call<Customer[]>(`/customers${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  customer: (id: number) => call<Customer & { transactions: Tx[] }>(`/customers/${id}`),
  editCustomer: (id: number, b: { name: string; title: string; phone: string; relation: string }) => call<Customer>(`/customers/${id}`, b),
  createCustomer: (b: { name: string; phone?: string; opening_balance: number }) => call<Customer>('/customers', b),
  transactions: () => call<Tx[]>('/transactions'),
  preview: (text: string, customer_id?: number, alternatives: string[] = [], last_customer_id?: number, item?: string) => call<Preview>('/transactions/preview', { text, customer_id, alternatives, last_customer_id, item }),
  shop: () => call<{ open: boolean; day: { opened_at: string; closed_at: string | null } | null }>('/shop'),
  shopAction: (a: 'open' | 'close') => call<{ open: boolean; say: string }>(`/shop/${a}`, {}),
  save: (b: { customer_id?: number; new_customer_name?: string; type: string; amount: number; description?: string; request_id: string; cash_part?: number }) =>
    call<{ customer: Customer; say: string; receipt_link: string }>('/transactions', b),
  alias: (heard: string, customer_id: number) => call('/aliases', { heard, customer_id }),
  remind: (id: number) => call<{ link: string }>(`/customers/${id}/remind`),
  notes: () => call<{ notes: Note[]; missed_report: string; forgot: string[] }>('/notes'),
  noteDone: (id: number) => call(`/notes/${id}/done`, {}),
  items: () => call<Item[]>('/inventory'),
  catalog: () => call<{ shop_type: string | null; types: { id: string; label: string }[]; items: Suggest[] }>('/catalog'),
  setShopType: (shop_type: string) => call<Shop>('/shop/profile', { shop_type }),
  addStock: (b: { text?: string; lines?: { name: string; qty: number }[] }) => call<{ items: Item[]; say: string }>('/stock/add', b),
  saveItem: (b: Omit<Item, 'id'>, id?: number) => call<Item>(id ? `/inventory/${id}` : '/inventory', b),
  deleteItem: (id: number) => call(`/inventory/${id}/delete`, {}),
  bill: (b: { text: string; lines: { item_id: number; qty: number }[]; customer_id?: number; mode?: string | null; cash_part?: number | null; request_id: string }) => call<Bill>('/bill', b),
  expenses: (items: { label: string; amount: number; category: string }[], request_id: string) => call<{ say: string }>('/expenses', { items, request_id }),
  scan: (image: string) => call<{ text: string }>('/scan', { image, media_type: 'image/jpeg' }),
  yesno: (text: string) => call<{ answer: 'yes' | 'no' | null }>('/yesno', { text }),
}

export const rs = (n: number) => '₹' + Math.abs(n).toLocaleString('en-IN', { maximumFractionDigits: 2 })
export const when = (iso: string) => new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z').toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
