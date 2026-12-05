// Copia os arquivos necessários de node_modules para public/lib
const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');
const targets = [
  ['bootstrap/dist', 'bootstrap'],
  ['bootstrap-icons/font', 'bootstrap-icons'],
  ['leaflet/dist', 'leaflet'],
  ['leaflet-draw/dist', 'leaflet-draw'],
];

for (const [from, to] of targets) {
  const src = path.join(root, 'node_modules', from);
  const dest = path.join(root, 'public', 'lib', to);
  if (!fs.existsSync(src)) {
    console.error(`[assets] Não encontrado: ${src}. Rode "npm install" primeiro.`);
    process.exit(1);
  }
  fs.rmSync(dest, { recursive: true, force: true });
  fs.cpSync(src, dest, { recursive: true });
  console.log(`[assets] ${from} -> public/lib/${to}`);
}
