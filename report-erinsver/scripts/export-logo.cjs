// Export the existing polygon-based SVG as a vector PDF for pdfLaTeX.
// Run from any directory: node report/scripts/export-logo.cjs
const fs = require('node:fs');
const path = require('node:path');
const report = path.resolve(__dirname, '..');
const svg = fs.readFileSync(path.join(report, '../frontend/src/assets/logo/movemint-logo-mint.svg'), 'utf8');
const box = svg.match(/viewBox="([^"]+)"/)[1].split(/\s+/).map(Number);
const shape = svg.match(/<path\b[^>]*>/)[0];
const data = shape.match(/\bd="([^"]+)"/)[1];
const color = shape.match(/\bfill="#([a-f\d]{6})"/i)[1];
if (/[A-Za-z]/.test(data.replace(/[MLZ]/g, ''))) throw new Error('Unsupported SVG path command');
const tokens = data.match(/[MLZ]|-?\d+(?:\.\d+)?/g);
const operations = [];
for (let i = 0; i < tokens.length;) {
  const command = tokens[i++];
  if (command === 'Z') operations.push('h');
  else if (command === 'M' || command === 'L') operations.push(`${tokens[i++]} ${tokens[i++]} ${command === 'M' ? 'm' : 'l'}`);
  else throw new Error(`Unsupported path token: ${command}`);
}
const rgb = color.match(/../g).map(v => (parseInt(v, 16) / 255).toFixed(6)).join(' ');
const stream = `q\n1 0 0 -1 0 ${box[3]} cm\n${rgb} rg\n${operations.join('\n')}\nf*\nQ\n`;
const objects = [
  '<< /Type /Catalog /Pages 2 0 R >>',
  '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
  `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${box[2]} ${box[3]}] /Resources << >> /Contents 4 0 R >>`,
  `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}endstream`,
];
let pdf = '%PDF-1.4\n';
const offsets = [0];
objects.forEach((object, i) => {
  offsets.push(Buffer.byteLength(pdf));
  pdf += `${i + 1} 0 obj\n${object}\nendobj\n`;
});
const start = Buffer.byteLength(pdf);
pdf += `xref\n0 5\n0000000000 65535 f \n${offsets.slice(1).map(v => `${String(v).padStart(10, '0')} 00000 n \n`).join('')}trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n${start}\n%%EOF\n`;
fs.mkdirSync(path.join(report, 'assets'), { recursive: true });
fs.writeFileSync(path.join(report, 'assets/movemint-logo.pdf'), pdf);
