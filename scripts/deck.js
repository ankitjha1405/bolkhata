// Builds docs/BolKhata-Finale.pptx. Run: NODE_PATH=<dir with pptxgenjs> node scripts/deck.js
const P = require('pptxgenjs');
const p = new P(); p.layout = 'LAYOUT_WIDE'; // 13.33 x 7.5
const C = { navy: '202C43', gold: 'D7A83D', red: 'D84C38', green: '26765C', paper: 'F5F0E4', line: 'EDE6D5', mute: '6B7280' };
const H = 'Archivo Black', B = 'Hind';

function slide(tag, title, dark) {
  const s = p.addSlide(); s.background = { color: dark ? C.navy : C.paper };
  if (tag) s.addText(tag.toUpperCase(), { x: .7, y: .45, w: 9, h: .35, fontFace: B, bold: true, fontSize: 13, color: C.gold, charSpacing: 3 });
  if (title) s.addText(title, { x: .7, y: .8, w: 11.9, h: 1, fontFace: H, fontSize: 34, color: dark ? 'FFFFFF' : C.navy });
  s.addText([{ text: 'BolKhata', options: { color: dark ? 'FFFFFF' : C.navy } }, { text: '.', options: { color: dark ? C.gold : C.red } }],
    { x: 11, y: 6.85, w: 2, h: .4, fontFace: H, fontSize: 14, align: 'right' });
  return s;
}
// three cards: [big, label, sub]
function cards(s, items, y = 2.3, accent = C.gold) {
  const w = (11.9 - .4 * (items.length - 1)) / items.length;
  items.forEach(([big, label, sub], i) => {
    const x = .7 + i * (w + .4);
    s.addShape(p.ShapeType.rect, { x, y, w, h: 3.6, fill: { color: 'FFFFFF' }, line: { color: C.line } });
    s.addShape(p.ShapeType.rect, { x, y, w, h: .12, fill: { color: accent }, line: { color: accent } });
    s.addText(big, { x: x + .35, y: y + .45, w: w - .7, h: 1.1, fontFace: H, fontSize: big.length > 6 ? 30 : 44, color: C.navy });
    s.addText(label, { x: x + .35, y: y + 1.65, w: w - .7, h: .6, fontFace: B, bold: true, fontSize: 19, color: C.navy });
    s.addText(sub, { x: x + .35, y: y + 2.25, w: w - .7, h: 1.2, fontFace: B, fontSize: 14, color: C.mute, valign: 'top' });
  });
}
const note = (s, t) => s.addText(t, { x: .7, y: 6.4, w: 10, h: .4, fontFace: B, fontSize: 10, color: C.mute });

// 1 Title
let s = slide(null, null, true);
s.addText([{ text: 'BolKhata', options: { color: 'FFFFFF' } }, { text: '.', options: { color: C.gold } }], { x: .7, y: 1.7, w: 12, h: 1.6, fontFace: H, fontSize: 88 });
s.addText('Bolo. Khata likh jayega.', { x: .7, y: 3.3, w: 12, h: .7, fontFace: B, bold: true, fontSize: 28, color: C.gold });
s.addText('Voice-first udhaar khata for kirana shops, in Hindi and Hinglish', { x: .7, y: 4, w: 12, h: .6, fontFace: B, fontSize: 20, color: 'D9E2E5' });
s.addText('Scaler × Wispr · India Runs on Voice · Finale, 13 Dec 2026   |   bolkhata.ankitjha1405.tech', { x: .7, y: 6.1, w: 10, h: .4, fontFace: B, fontSize: 12, color: '9AA1A8' });

// 2 Problem
s = slide('Problem', 'Udhaar runs the kirana. It still lives on paper.');
cards(s, [['Mid-rush', 'No time to type', 'Entries happen at the counter, one hand on the goods.'],
  ['₹ lost', 'Missed entry = money gone', 'Or a fight with a regular customer.'],
  ['English UI', 'Apps assume typing', 'Shopkeepers think and talk in Hindi.']], 2.3, C.red);

// 3 User + market
s = slide('User & market', 'Who we build for');
cards(s, [['12–15M', 'Kirana stores in India', 'Redseer 2024: 15M+; Invest India: ~13M'],
  ['10M', 'Already use a digital khata', 'Khatabook monthly active merchants (2022)'],
  ['1st user', 'Hindi-speaking kirana owner', 'Gives daily udhaar to regulars. Then chemists, dairies.']]);
note(s, 'Sources: Redseer via IANS (Sep 2024) · Invest India "Modernization of kirana stores" · Business Standard (Jan 2022). Real-user interviews: see "What we don\'t know yet".');

// 4 Solution / demo flow
s = slide('Solution', 'Just say it. BolKhata writes the khata.', true);
[['BolKhata', 'Namaste! Aaj kya entry karni hai?'], ['Dukaan', 'Ramesh ko 250 rupaye ka samaan udhaar diya.'],
 ['BolKhata', 'Ramesh Kumar ke khate mein 250 jod doon?'], ['Dukaan', 'Haan.'],
 ['BolKhata', 'Ho gaya! Ramesh ka total udhaar ab ₹750.']].forEach(([who, t], i) => {
  const me = who === 'Dukaan', y = 2.05 + i * .9;
  s.addShape(p.ShapeType.roundRect, { x: me ? 6.4 : .7, y, w: 6.2, h: .72, rectRadius: .15, fill: { color: me ? C.gold : '2E3C58' }, line: { color: me ? C.gold : '2E3C58' } });
  s.addText(t, { x: (me ? 6.4 : .7) + .25, y, w: 5.8, h: .72, fontFace: B, bold: me, fontSize: 17, color: me ? C.navy : 'FFFFFF', valign: 'middle' });
});
s.addText('Live demo →', { x: .7, y: 6.6, w: 4, h: .5, fontFace: H, fontSize: 18, color: C.gold });

// 5 Competition
s = slide('Competitive edge', 'Why switch to BolKhata?');
const hd = o => ({ text: o, options: { bold: true, color: 'FFFFFF', fill: { color: C.navy } } });
const Y = '✓', N = '—';
s.addTable([
  [hd(''), hd('Paper bahi'), hd('Khatabook / OkCredit'), hd('BolKhata')],
  ['Entry speed at the counter', 'Fast', 'Slow (typing)', { text: 'Fast (one sentence)', options: { bold: true, color: C.green } }],
  ['Needs literacy / typing', 'Writing', 'Yes, forms', { text: 'No, just speak', options: { bold: true, color: C.green } }],
  ['Hindi / Hinglish voice entry', N, N, { text: Y, options: { bold: true, color: C.green } }],
  ['Auto balance + reminders', N, Y, { text: Y, options: { bold: true, color: C.green } }],
  ['Cost per entry', '₹0', '₹0', { text: '₹0 (no paid AI)', options: { bold: true, color: C.green } }],
], { x: .7, y: 2.1, w: 11.9, colW: [3.8, 2.4, 3, 2.7], fontFace: B, fontSize: 16, color: C.navy, rowH: .62, border: { type: 'solid', color: C.line, pt: 1 }, fill: { color: 'FFFFFF' } });
s.addText('Moat: a parser that learns each shop\'s names & items + trust built door-to-door.', { x: .7, y: 6.1, w: 11.9, h: .5, fontFace: B, bold: true, fontSize: 16, color: C.red });

// 6 Adoption
s = slide('Adoption plan', 'Start with one neighbourhood');
cards(s, [['50–100', 'Shops, one area', 'Install in person, load their customers, watch 2 weeks.'],
  ['>50%', 'Entries by voice (target)', 'Track spoken vs corrected entries, 30-day retention.'],
  ['Shop → shop', 'Grow by referral', 'Via distributors who supply them, Hindi demo videos.']], 2.3, C.green);
note(s, 'Targets, not results. Pilot not started yet.');

// 7 Tech
s = slide('Technical depth', 'What we built ourselves (not a chatbot)');
const flow = ['🎙  Chrome speech\n(top-5 guesses)', 'Own Hindi/Hinglish\nparser', 'Confirm by\n"haan"', 'Atomic save\n(FastAPI + SQL)', '🔊  Speaks\nnew balance'];
flow.forEach((t, i) => {
  const x = .7 + i * 2.45;
  s.addShape(p.ShapeType.roundRect, { x, y: 2.2, w: 2.1, h: 1.3, rectRadius: .12, fill: { color: i === 1 ? C.navy : 'FFFFFF' }, line: { color: C.navy, width: 1.5 } });
  s.addText(t, { x, y: 2.2, w: 2.1, h: 1.3, align: 'center', valign: 'middle', fontFace: B, bold: true, fontSize: 14, color: i === 1 ? 'FFFFFF' : C.navy });
  if (i < 4) s.addText('→', { x: x + 2.1, y: 2.5, w: .35, h: .6, align: 'center', fontSize: 22, bold: true, color: C.gold });
});
[['Number words', '"dedh hazaar" → ₹1,500'], ['Many in one breath', '3 entries, 1 confirm'], ['Self-correction', '"500… nahi, 300" → 300'],
 ['Learns names', '"remix" → Ramesh'], ['Safety', 'Duplicate + risk warnings'], ['Offline', 'Queued, replayed later']].forEach(([a, b], i) => {
  const x = .7 + (i % 3) * 4, y = 4 + Math.floor(i / 3) * 1.1;
  s.addText([{ text: a + '\n', options: { bold: true, color: C.navy, fontSize: 16 } }, { text: b, options: { color: C.mute, fontSize: 14 } }], { x, y, w: 3.8, h: .95, fontFace: B, valign: 'top' });
});

// 8 Risks
s = slide('Risks', 'What could kill it, and our fallback');
s.addTable([
  [hd('Risk'), hd('Fallback')],
  ['Speech API mishears / goes down', 'Nothing saves without "haan"; type or tap does the same job; can swap to Whisper'],
  ['API cost at scale', 'No paid AI today: browser speech + own parser = ₹0 per entry'],
  ['Wrong amount saved', 'Read-back confirm, ₹10L cap, duplicate check, server-side balance'],
  ['Consent & data privacy', 'Phone + PIN login, per-shop data; reminders sent only when shop chooses'],
  ['Chrome-only, noisy shops', 'Installable app; next: on-device model for any phone'],
], { x: .7, y: 2.1, w: 11.9, colW: [4.2, 7.7], fontFace: B, fontSize: 15, color: C.navy, rowH: .7, border: { type: 'solid', color: C.line, pt: 1 }, fill: { color: 'FFFFFF' } });

// 9 Unknowns
s = slide('Honest gaps', 'What we don\'t know yet', true);
['Accuracy in a real, noisy shop (tested by us, not by shopkeepers yet)', 'Will shopkeepers trust voice over their paper bahi?',
 'Willingness to pay, and who pays: shop or distributor', 'How well it handles other dialects beyond Hindi/Hinglish'].forEach((t, i) =>
  s.addText([{ text: '?  ', options: { color: C.gold, bold: true } }, { text: t, options: { color: 'FFFFFF' } }], { x: .7, y: 2.2 + i * .95, w: 11.9, h: .8, fontFace: B, fontSize: 22 }));

// 10 Close
s = slide(null, null, true);
s.addText('Every shop that speaks Hindi\ncan now keep a khata.', { x: .7, y: 1.8, w: 12, h: 2, fontFace: H, fontSize: 40, color: 'FFFFFF' });
s.addText('Try it: bolkhata.ankitjha1405.tech   ·   github.com/ankitjha1405/bolkhata', { x: .7, y: 4.3, w: 12, h: .6, fontFace: B, bold: true, fontSize: 20, color: C.gold });
s.addText('Ankit Kumar Jha', { x: .7, y: 5, w: 12, h: .5, fontFace: B, fontSize: 16, color: 'D9E2E5' });

p.writeFile({ fileName: __dirname + '/../docs/BolKhata-Finale.pptx' }).then(f => console.log(f));
