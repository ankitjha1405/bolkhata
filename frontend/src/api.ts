export type Customer = { id: number; name: string; phone: string | null; opening_balance: number; balance: number; created_at: string; last_activity: string | null; score?: number }
export type Tx = { id: number; customer_id: number; customer_name: string; type: 'CREDIT' | 'PAYMENT'; amount: number; description: string | null; created_at: string }
export type Note = { id: number; kind: 'todo' | 'missed'; text: string; customer_id: number | null; customer_name: string | null; item: string | null; due: string | null; done: number; created_at: string }
export type Dashboard = { today_credit: number; today_payments: number; total_outstanding: number; customer_count: number; recent: Tx[] }
export type Preview = {
  status: 'confirm' | 'new_customer' | 'ambiguous' | 'missing_amount' | 'missing_customer' | 'invalid_amount' | 'unclear' | 'unknown_customer' | 'answer' | 'multi' | 'remind' | 'missing_intent' | 'shop' | 'noted' | 'missing_item'
  intent: string; name: string | null; amount: number | null; say: string; heard: string; items?: string | null
  customer?: Customer; matches?: Customer[]; new_balance?: number; duplicate?: boolean; risk?: string | null; link?: string; action?: 'open' | 'close'; todo?: string[]
  entries?: { customer: Customer; intent: 'CREDIT' | 'PAYMENT'; amount: number; items: string | null; new_balance: number }[]
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api${path}`, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail?.toString() || `Server error ${r.status}`)
  return r.json()
}

export const api = {
  dashboard: () => call<Dashboard>('/dashboard'),
  customers: (q = '') => call<Customer[]>(`/customers${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  customer: (id: number) => call<Customer & { transactions: Tx[] }>(`/customers/${id}`),
  createCustomer: (b: { name: string; phone?: string; opening_balance: number }) => call<Customer>('/customers', b),
  transactions: () => call<Tx[]>('/transactions'),
  preview: (text: string, customer_id?: number, alternatives: string[] = [], last_customer_id?: number, item?: string) => call<Preview>('/transactions/preview', { text, customer_id, alternatives, last_customer_id, item }),
  shop: () => call<{ open: boolean; day: { opened_at: string; closed_at: string | null } | null }>('/shop'),
  shopAction: (a: 'open' | 'close') => call<{ open: boolean; say: string }>(`/shop/${a}`, {}),
  save: (b: { customer_id?: number; new_customer_name?: string; type: string; amount: number; description?: string; request_id: string }) =>
    call<{ customer: Customer; say: string; receipt_link: string }>('/transactions', b),
  alias: (heard: string, customer_id: number) => call('/aliases', { heard, customer_id }),
  remind: (id: number) => call<{ link: string }>(`/customers/${id}/remind`),
  notes: () => call<{ notes: Note[]; missed_report: string; forgot: string[] }>('/notes'),
  noteDone: (id: number) => call(`/notes/${id}/done`, {}),
  yesno: (text: string) => call<{ answer: 'yes' | 'no' | null }>('/yesno', { text }),
}

export const rs = (n: number) => '₹' + Math.abs(n).toLocaleString('en-IN', { maximumFractionDigits: 2 })
export const when = (iso: string) => new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z').toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
