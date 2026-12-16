// Confere as regras de CSS do projeto: toda medida em --shy-responsive-unit e nenhum shorthand.
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';

const UNIT = /(?<![\w#-])\d*\.?\d+(px|rem|em|pt|ch|ex|vh|vw|vmin|vmax|dvh|dvw|svh|lvh|cqw|cqh)\b/;
const SHORTHAND =
  /^\s*(margin|padding|border|border-(top|right|bottom|left|width|style|color|radius)|flex|flex-flow|gap|background|font|inset|grid|grid-area|grid-row|grid-column|grid-template|place-(items|content|self)|overflow|transition|animation|outline|text-decoration|list-style|(margin|padding)-(block|inline)|columns)\s*:/;

const files = readdirSync('src', { recursive: true }).map((f) => join('src', f));
const problems = [];

const styleBlocks = (file, text) => {
  if (file.endsWith('.scss')) return [[text, 0]];
  return [...text.matchAll(/styles:\s*`([^`]*)`/g)].map((m) => [
    m[1],
    text.slice(0, m.index).split('\n').length - 1,
  ]);
};

for (const file of files.filter((f) => /(\.scss|(?<!\.spec)\.ts)$/.test(f))) {
  for (const [css, offset] of styleBlocks(file, readFileSync(file, 'utf8'))) {
    css.split('\n').forEach((raw, i) => {
      const line = raw.replace(/\/\/.*$/, '');
      const where = `${file}:${i + 1 + offset}`;
      if (UNIT.test(line)) problems.push(`${where} unidade proibida: ${line.trim()}`);
      if (SHORTHAND.test(line)) problems.push(`${where} shorthand: ${line.trim()}`);
      if (/--responsive-unit/.test(line)) problems.push(`${where} use --shy-responsive-unit`);
    });
  }
}
// medidas escritas direto no HTML também contam
for (const file of files.filter((f) => /\.html$/.test(f) && !f.endsWith('index.html'))) {
  readFileSync(file, 'utf8')
    .split('\n')
    .forEach((line, i) => {
      if (/\sstyle="/.test(line)) problems.push(`${file}:${i + 1} style inline`);
    });
}

if (problems.length) {
  console.error(problems.join('\n'));
  process.exit(1);
}
console.log('CSS ok');
