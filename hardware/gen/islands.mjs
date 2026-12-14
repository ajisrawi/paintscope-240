// Dead-copper removal for OpenPCB pours.
//
// OpenPCB fills a pour everywhere its outline allows and the Gerber export keeps every fragment, including islands
// that no pad, trace or via of the pour's net touches (slivers left between other-net copper). Those float
// electrically and thin ones can lift during fabrication. This module finds them with OpenPCB's own pour rasteriser
// (the one `openpcb pourcheck` uses, which draws the pour exactly as the Gerber export does) and covers each dead
// island with a pour void (`p.voids`, honoured by the fill, the Gerber export and the checks).
//
// The rasteriser keeps its label grid internal, so at run time the editor's compiled modules are copied from the
// installed tool into hardware/gen/.toolcache and pours.js gets a one-line hook that hands each zone's label grid to
// a callback. The installed tool is never modified; the cache is regenerated on every run.
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const NOTE = 'dead pour island';

async function loadPours(toolRoot) {
  const src = join(toolRoot, 'packages', 'cli', 'dist');
  const dst = join(HERE, '.toolcache', 'dist');
  rmSync(join(HERE, '.toolcache'), { recursive: true, force: true });
  mkdirSync(dst, { recursive: true });
  cpSync(join(src, 'editor'), join(dst, 'editor'), { recursive: true });
  writeFileSync(join(dst, 'package.json'), '{"type":"module"}');
  const f = join(dst, 'editor', 'src', 'pours.js');
  let js = readFileSync(f, 'utf8');
  const anchor = '    // ---- per-net union-find ----';
  if (!js.includes(anchor) || !js.includes('const itemIsland = [];')) throw new Error('islands.mjs: pours.js layout changed, update the hook');
  // hand every zone's label grid to opts.onZone, right after the zone was labelled and its items were mapped
  js = js.replace('        islands.push({ net: z.net, layer, islands: labelGrid() });',
    '        islands.push({ net: z.net, layer, islands: labelGrid() });\n        const __zi = zi;');
  js = js.replace(/(itemIsland\.push\(\[`via:\$\{v\.id\}`, `\$\{zi\}:\$\{l\}`\]\);\n\s+\}\n)(\s+\}\);\n)/,
    (_, a, b) => `${a}        opts.onZone?.({ zi: __zi, z, layer, label, NX, NY, X0, Y0, RES, used: new Set(itemIsland.filter(([, s]) => s.startsWith(__zi + ':')).map(([, s]) => +s.split(':')[1])) });\n${b}`);
  if (!js.includes('opts.onZone?.(')) throw new Error('islands.mjs: could not place the zone hook in pours.js');
  writeFileSync(f, js);
  return (await import(pathToFileURL(f).href)).pourConnectivity;
}

/** Cover every dead pour island of `boardFile` with a void. Returns { removed: {layer: n}, voids: n }. */
export async function removeDeadIslands(boardFile, toolRoot, { reset = true } = {}) {
  const pourConnectivity = await loadPours(toolRoot);
  const p = JSON.parse(readFileSync(boardFile, 'utf8'));
  if (reset) p.voids = (p.voids ?? []).filter((v) => v.note !== NOTE);   // start from the routed fill
  const add = [], removed = {};
  pourConnectivity(p, {
    onZone: ({ layer, label, NX, NY, X0, Y0, RES, used }) => {
      // bounding box (in cells) of every island label
      const box = new Map();
      for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) {
        const l = label[j * NX + i]; if (!l) continue;
        const b = box.get(l); if (!b) box.set(l, [i, j, i, j]); else { if (i < b[0]) b[0] = i; if (i > b[2]) b[2] = i; if (j < b[1]) b[1] = j; if (j > b[3]) b[3] = j; }
      }
      const live = (l) => used.has(l);
      const pad = RES;   // one cell of margin: the raster sits within a cell of the exact Gerber outline
      const rect = (i0, j0, i1, j1) => {
        const x1 = X0 + i0 * RES - pad, y1 = Y0 + j0 * RES - pad, x2 = X0 + (i1 + 1) * RES + pad, y2 = Y0 + (j1 + 1) * RES + pad;
        return [{ x: x1, y: y1 }, { x: x2, y: y1 }, { x: x2, y: y2 }, { x: x1, y: y2 }];
      };
      for (const [l, [i0, j0, i1, j1]] of box) {
        if (live(l)) continue;
        removed[layer] = (removed[layer] ?? 0) + 1;
        // one rectangle when the island's box (plus margin) holds no live copper, else one rectangle per row run
        let clean = true;
        for (let j = Math.max(0, j0 - 1); clean && j <= Math.min(NY - 1, j1 + 1); j++) for (let i = Math.max(0, i0 - 1); i <= Math.min(NX - 1, i1 + 1); i++) { const q = label[j * NX + i]; if (q && q !== l && live(q)) { clean = false; break; } }
        if (clean) { add.push({ layer, points: rect(i0, j0, i1, j1) }); continue; }
        // row runs of the island, merged downwards while a run spans the same columns (no margin: live copper is near)
        let open = new Map();
        const flush = (r) => add.push({ layer, points: [{ x: X0 + r.i * RES, y: Y0 + r.j0 * RES }, { x: X0 + (r.e + 1) * RES, y: Y0 + r.j0 * RES }, { x: X0 + (r.e + 1) * RES, y: Y0 + (r.j1 + 1) * RES }, { x: X0 + r.i * RES, y: Y0 + (r.j1 + 1) * RES }] });
        for (let j = j0; j <= j1; j++) {
          const next = new Map();
          let i = i0;
          while (i <= i1) {
            if (label[j * NX + i] !== l) { i++; continue; }
            let e = i; while (e + 1 <= i1 && label[j * NX + e + 1] === l) e++;
            const k = `${i}:${e}`, prev = open.get(k);
            if (prev) { prev.j1 = j; next.set(k, prev); open.delete(k); } else next.set(k, { i, e, j0: j, j1: j });
            i = e + 1;
          }
          for (const r of open.values()) flush(r);
          open = next;
        }
        for (const r of open.values()) flush(r);
      }
    },
  });
  let id = p.nextId ?? 1;
  for (const v of add) p.voids.push({ id: id++, layer: v.layer, points: v.points, note: NOTE });
  p.nextId = id;
  writeFileSync(boardFile, JSON.stringify(p));
  return { removed, voids: add.length };
}

/** Remove dead islands until none are left (a void can split off a new sliver next to live copper). */
export async function cleanPours(boardFile, toolRoot, maxPasses = 4) {
  const passes = [];
  for (let k = 0; k < maxPasses; k++) {
    const r = await removeDeadIslands(boardFile, toolRoot, { reset: k === 0 });
    passes.push(r);
    const left = await deadIslands(boardFile, toolRoot);
    if (Object.values(left.dead).every((n) => n === 0)) return { passes, left };
    if (k === maxPasses - 1 || (k > 0 && JSON.stringify(r.removed) === JSON.stringify(passes[k - 1].removed))) return { passes, left };   // what is left is not pour copper (spoke tips)
  }
}

/** Count dead islands (after removal this should be 0 everywhere). */
export async function deadIslands(boardFile, toolRoot) {
  const pourConnectivity = await loadPours(toolRoot);
  const p = JSON.parse(readFileSync(boardFile, 'utf8'));
  const out = {};
  const r = pourConnectivity(p, { onZone: ({ layer, label, NX, NY, used }) => {
    const seen = new Set(); for (let k = 0; k < NX * NY; k++) if (label[k] && !used.has(label[k])) seen.add(label[k]);
    out[layer] = seen.size;
  } });
  return { opens: r.opens, dead: out };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const [board, tool = join(HERE, '..', '..', '..', 'PCB Router 2022')] = process.argv.slice(2);
  if (!existsSync(board)) throw new Error('usage: node islands.mjs <board.openboard.json> [toolRoot]');
  console.log('before', JSON.stringify(await deadIslands(board, tool)));
  console.log(JSON.stringify(await cleanPours(board, tool)));
}
