// PPTX = one full-bleed image per page of docs/BolKhata-Finale.pdf (design lives in docs/deck.html).
// shortcut: slides are images, not editable text; edit deck.html and rerun.
// Run: pdftoppm -r 150 -png docs/BolKhata-Finale.pdf <dir>/hi && NODE_PATH=<pptxgenjs> node scripts/deck.js <dir>
const P = require('pptxgenjs'), fs = require('fs'), dir = process.argv[2];
const p = new P(); p.layout = 'LAYOUT_WIDE';
fs.readdirSync(dir).filter(f => /^hi-\d+\.png$/.test(f)).sort().forEach(f =>
  p.addSlide().addImage({ path: `${dir}/${f}`, x: 0, y: 0, w: 13.333, h: 7.5 }));
p.writeFile({ fileName: __dirname + '/../docs/BolKhata-Finale.pptx' }).then(console.log);
