/** Roman Hinglish -> Devanagari for the Hindi voice. Chrome's hi-IN voice and Sarvam both read
 *  Roman letters as English ("Kya" -> "kay"); in Devanagari they pronounce it right.
 *  Rules handle names and most words; FIX holds words the rules get wrong (nasals, ड़, English loanwords). */

const FIX: Record<string, string> = {
  hai: 'है', hain: 'हैं', mein: 'में', main: 'मैं', nahi: 'नहीं', nahin: 'नहीं', haan: 'हाँ', kya: 'क्या', kyun: 'क्यों',
  yeh: 'यह', woh: 'वह', hoon: 'हूँ', doon: 'दूँ', loon: 'लूँ', karoon: 'करूँ', likhoon: 'लिखूँ', dungi: 'दूँगी', jayega: 'जाएगा',
  aap: 'आप', aapka: 'आपका', aapki: 'आपकी', aapne: 'आपने', naapka: 'नापका', jod: 'जोड़', jodo: 'जोड़ो', jodiye: 'जोड़िए', chhodo: 'छोड़ो',
  thoda: 'थोड़ा', thodi: 'थोड़ी', bada: 'बड़ा', badh: 'बढ़', padosi: 'पड़ोसी', dhundho: 'ढूँढो', ladka: 'लड़का', pehle: 'पहले', pehla: 'पहला', pehli: 'पहली',
  kaha: 'कहा', kahan: 'कहाँ', yahan: 'यहाँ', wahan: 'वहाँ', sab: 'सब', ab: 'अब', abhi: 'अभी', aur: 'और', ya: 'या', ki: 'की', ke: 'के', ka: 'का',
  ko: 'को', se: 'से', ne: 'ने', par: 'पर', tak: 'तक', bhi: 'भी', hi: 'ही', to: 'तो', is: 'इस', isi: 'इसी', jo: 'जो', ho: 'हो', de: 'दे', do: 'दो',
  ek: 'एक', teen: 'तीन', kal: 'कल', aaj: 'आज', din: 'दिन', ji: 'जी', mana: 'मना', kis: 'किस', kaun: 'कौन', kaunsa: 'कौनसा', kaunse: 'कौनसे',
  kitna: 'कितना', kitne: 'कितने', kuch: 'कुछ', koi: 'कोई', baaki: 'बाकी', udhaar: 'उधार', rupaye: 'रुपये', khata: 'खाता', khate: 'खाते',
  dukaan: 'दुकान', grahak: 'ग्राहक', grahakon: 'ग्राहकों', saaman: 'सामान', maal: 'माल', hisaab: 'हिसाब', hisab: 'हिसाब', theek: 'ठीक',
  karein: 'करें', bhejein: 'भेजें', hatayein: 'हटाएँ', dein: 'दें', liye: 'लिए', diye: 'दिए', aaye: 'आए', gaye: 'गए', chahiye: 'चाहिए',
  banaiye: 'बनाइए', bataiye: 'बताइए', boliye: 'बोलिए', dabaiye: 'दबाइए', chuniye: 'चुनिए', bhejiye: 'भेजिए', kariye: 'करिए', likhiye: 'लिखिए',
  lijiye: 'लीजिए', poochiye: 'पूछिए', daaliye: 'डालिए', mangaiye: 'मँगाइए', uthaiye: 'उठाइए', chalaiye: 'चलाइए', daal: 'डाल', dabao: 'दबाओ',
  dobara: 'दोबारा', bahut: 'बहुत', zyada: 'ज़्यादा', sabse: 'सबसे', savdhaan: 'सावधान', dhyaan: 'ध्यान', taiyaar: 'तैयार', shayad: 'शायद',
  namaste: 'नमस्ते', samjhi: 'समझी', samajh: 'समझ', awaaz: 'आवाज़', maalik: 'मालिक', sakti: 'सकती', sakte: 'सकते', sakta: 'सकता',
  advance: 'एडवांस', cash: 'कैश', stock: 'स्टॉक', entry: 'एंट्री', entries: 'एंट्रीज़', update: 'अपडेट', whatsapp: 'व्हाट्सऐप', message: 'मैसेज',
  button: 'बटन', total: 'टोटल', bill: 'बिल', payment: 'पेमेंट', save: 'सेव', cancel: 'कैंसल', internet: 'इंटरनेट', net: 'नेट', mic: 'माइक',
  account: 'अकाउंट', customer: 'कस्टमर', reminder: 'रिमाइंडर', receipt: 'रसीद', duplicate: 'डुप्लिकेट', minute: 'मिनट', product: 'प्रोडक्ट',
  kilo: 'किलो', packet: 'पैकेट', litre: 'लीटर', gram: 'ग्राम', email: 'ईमेल', otp: 'ओटीपी', pin: 'पिन', number: 'नंबर', mobile: 'मोबाइल',
  phone: 'फ़ोन', shop: 'शॉप', open: 'ओपन', close: 'क्लोज़', check: 'चेक', record: 'रिकॉर्ड', list: 'लिस्ट', note: 'नोट', test: 'टेस्ट',
  sample: 'सैंपल', demand: 'डिमांड', pending: 'पेंडिंग', missed: 'मिस्ड', screen: 'स्क्रीन', server: 'सर्वर', try: 'ट्राई', ok: 'ओके',
  bolkhata: 'बोलखाता', hmm: 'हम्म', due: 'ड्यू', recent: 'रीसेंट', verify: 'वेरीफ़ाई', login: 'लॉगिन', online: 'ऑनलाइन', offline: 'ऑफ़लाइन',
  upi: 'यूपीआई', hatao: 'हटाओ', address: 'एड्रेस', digit: 'डिजिट', unit: 'यूनिट', app: 'ऐप', aunty: 'आंटी', sunai: 'सुनाई', hamari: 'हमारी', purana: 'पुराना',
  bhasha: 'भाषा', wale: 'वाले', dilana: 'दिलाना', dilane: 'दिलाने', chahte: 'चाहते', banakar: 'बनाकर', kumar: 'कुमार', lal: 'लाल', rajesh: 'राजेश',
  rakam: 'रकम', khatam: 'ख़त्म', per: 'पर', mahine: 'महीने', galat: 'ग़लत', kata: 'काटा', ramesh: 'रमेश', sharma: 'शर्मा', devi: 'देवी', maggi: 'मैगी', surf: 'सर्फ़', excel: 'एक्सेल', kaju: 'काजू', aloo: 'आलू', rin: 'रिन', cheeni: 'चीनी',
}

const V: [string, string, string][] = [ // roman, independent vowel, matra
  ['aa', 'आ', 'ा'], ['ai', 'ऐ', 'ै'], ['au', 'औ', 'ौ'], ['ee', 'ई', 'ी'], ['ii', 'ई', 'ी'], ['oo', 'ऊ', 'ू'], ['ou', 'औ', 'ौ'],
  ['a', 'अ', ''], ['i', 'इ', 'ि'], ['u', 'उ', 'ु'], ['e', 'ए', 'े'], ['o', 'ओ', 'ो'],
]
const C: [string, string][] = [
  ['chh', 'छ'], ['ksh', 'क्ष'], ['kh', 'ख'], ['gh', 'घ'], ['ch', 'च'], ['jh', 'झ'], ['th', 'थ'], ['dh', 'ध'], ['ph', 'फ'], ['bh', 'भ'],
  ['sh', 'श'], ['ng', 'ं'], ['k', 'क'], ['g', 'ग'], ['c', 'क'], ['j', 'ज'], ['t', 'त'], ['d', 'द'], ['n', 'न'], ['p', 'प'], ['b', 'ब'],
  ['m', 'म'], ['y', 'य'], ['r', 'र'], ['l', 'ल'], ['v', 'व'], ['w', 'व'], ['s', 'स'], ['h', 'ह'], ['f', 'फ़'], ['z', 'ज़'], ['q', 'क'], ['x', 'क्स'],
]

function word(w: string): string {
  const low = w.toLowerCase()
  if (FIX[low]) return FIX[low]
  let out = '', i = 0, prevC = false
  while (i < low.length) {
    const v = V.find(([r]) => low.startsWith(r, i))
    if (v) {
      const end = i + v[0].length === low.length
      const vowelNext = !end && /[aeiou]/.test(low[i + v[0].length])
      if (prevC) out += (end || vowelNext) && v[0] === 'a' ? 'ा' : end && v[0] === 'i' ? 'ी' : v[2] // Hinglish final a/i are long: gaya, nahi, banao
      else out += end && v[0] === 'a' ? 'आ' : end && v[0] === 'i' ? 'ई' : v[1] // hua, hui
      i += v[0].length; prevC = false; continue
    }
    const c = C.find(([r]) => low.startsWith(r, i))
    if (!c) { out += low[i]; i++; prevC = false; continue }
    if (c[1] === 'ं') { out += 'ंग'; i += 2; prevC = true; continue } // karenge, maanga
    if (prevC) out += '्' // consonant cluster: halant joins them
    out += c[1]; i += c[0].length; prevC = true
  }
  return out
}

/** Convert only Roman words; digits, ₹, punctuation and existing Devanagari pass through. */
export const toDeva = (text: string) => text.replace(/[A-Za-z]+/g, word)
