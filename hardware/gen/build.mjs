// Builds the PaintScope schematic (OpenSchematic) and PCB (OpenBoard) from design.mjs with the openpcb suite.
//   node hardware/gen/build.mjs [--no-route]
// Outputs in hardware/out/<board>/.
import { readFileSync, writeFileSync, mkdirSync, readdirSync, existsSync } from 'node:fs';
import { spawnSync } from 'node:child_process';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import * as D from './design.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const HW = join(HERE, '..');
const OPENPCB = process.env.OPENPCB_HOME ?? join(HERE, '..', '..', '..', 'PCB Router 2022');   // OpenPCB checkout next to this project
const KICAD = process.env.KICAD_SHARE ?? 'C:/Program Files/KiCad/10.0/share/kicad';
const CLI = join(OPENPCB, 'packages/cli/dist/cli/src/openpcb.js');
const mod = (m) => import(pathToFileURL(join(OPENPCB, 'packages/cli/dist/schematic/src', m)).href);
const { importKicadSymbolLibrary } = await mod('kicadsch.js');
const { basicLibrary } = await mod('library.js');
const { newDesign, newPage, nid, instPins, PAGE_SIZES } = await mod('model.js');
const ROUTE = !process.argv.includes('--no-route');
const POST_ONLY = process.argv.includes('--post-only');   // keep the routed board, redo post-route fixes + outputs

function cli(...args) {
  const r = spawnSync(process.execPath, [CLI, ...args.map(String)], { encoding: 'utf8', maxBuffer: 1 << 28 });
  const out = (r.stdout || r.stderr || '').trim();
  let j; try { j = JSON.parse(out.split('\n').pop()); } catch { j = { ok: false, raw: out.slice(0, 2000) }; }
  if (r.status !== 0 && r.status !== 2) throw new Error(`openpcb ${args[0]} failed: ${out.slice(0, 1500)}`);
  return j;
}

// ───────────── custom KiCad symbols (TRA_240_097, FS8205A) ─────────────
function kicadSym(name, ref, fp, desc, left, right, bottom, hiddenAt = {}) {
  // left/right: [number, name, type]; bottom: [number, name, type]; hiddenAt: { visibleNumber: [hidden numbers] }
  const P = 2.54, rows = Math.max(left.length, right.length), h = (rows + 1) * P, w = 2 * Math.max(7.62, Math.ceil((bottom.length + 1) * P / 2 / P) * P);
  const top = h / 2, bot = -h / 2;
  const pin = (t, x, y, a, nm, num, hide = false) => `      (pin ${t} line (at ${x.toFixed(2)} ${y.toFixed(2)} ${a}) (length 2.54)${hide ? ' hide' : ''} (name "${nm}" (effects (font (size 1.27 1.27)))) (number "${num}" (effects (font (size 1.27 1.27)))))`;
  const lines = [];
  left.forEach(([n, nm, t], i) => lines.push(pin(t, -w / 2 - 2.54, top - (i + 1) * P, 0, nm, n)));
  right.forEach(([n, nm, t], i) => lines.push(pin(t, w / 2 + 2.54, top - (i + 1) * P, 180, nm, n)));
  bottom.forEach(([n, nm, t], i) => {
    const x = -((bottom.length - 1) * P) / 2 + i * P;
    lines.push(pin(t, x, bot - 2.54, 90, nm, n));
    for (const hn of hiddenAt[n] ?? []) lines.push(pin(t, x, bot - 2.54, 90, nm, hn, true));
  });
  return `  (symbol "${name}" (in_bom yes) (on_board yes)
    (property "Reference" "${ref}" (at 0 ${(top + 1.27).toFixed(2)} 0) (effects (font (size 1.27 1.27))))
    (property "Value" "${name}" (at 0 ${(bot - 5).toFixed(2)} 0) (effects (font (size 1.27 1.27))))
    (property "Footprint" "${fp}" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
    (property "Description" "${desc}" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
    (symbol "${name}_0_1" (rectangle (start ${(-w / 2).toFixed(2)} ${top.toFixed(2)}) (end ${(w / 2).toFixed(2)} ${bot.toFixed(2)}) (stroke (width 0.254) (type default)) (fill (type background))))
    (symbol "${name}_1_1"
${lines.join('\n')}
    )
  )`;
}
const customLib = `(kicad_symbol_lib (version 20211014) (generator paintscope_build)
${kicadSym('TRA_240_097', 'U', 'QFN-40-1EP_5x5mm_P0.4mm_EP3.6x3.6mm_ThermalVias', '240 GHz FMCW radar transceiver, 45 GHz BW, antenna on chip (indie Semiconductor)',
  [['1', 'VCC', 'power_in'], ['10', 'VCC', 'power_in'], ['25', 'VCC', 'power_in'], ['30', 'VCC', 'power_in'], ['21', 'TXen', 'input'], ['23', 'RXen', 'input'], ['24', 'VCOen', 'input'], ['26', 'DIVen', 'input'], ['38', 'RCP', 'input'], ['22', 'INJen', 'input'], ['29', 'TXpwr', 'input'], ['39', 'Vfine', 'input'], ['40', 'Vcrs', 'input']],
  [['2', 'LOout', 'output'], ['34', 'LOin', 'input'], ['36', 'INJin', 'input'], ['4', 'DIV_op', 'output'], ['5', 'DIV_on', 'output'], ['8', 'IF_Ip', 'output'], ['9', 'IF_In', 'output'], ['7', 'IF_Qp', 'output'], ['6', 'IF_Qn', 'output'], ['27', 'Temp', 'output'], ['28', 'PD', 'output']],
  [['3', 'GND', 'power_in']], { 3: ['11', '12', '13', '14', '15', '16', '17', '18', '19', '20', '31', '32', '33', '35', '37', '41'] })}
${kicadSym('FS8205A', 'Q', 'TSSOP-8_4.4x3mm_P0.65mm', 'Dual N-channel MOSFET, common drain, Li-ion protection',
  [['2', 'S1', 'passive'], ['3', 'S1', 'passive'], ['4', 'G1', 'input']], [['7', 'S2', 'passive'], ['6', 'S2', 'passive'], ['5', 'G2', 'input']], [['1', 'D12', 'passive'], ['8', 'D12', 'passive']])}
)
`;
mkdirSync(join(HW, 'lib'), { recursive: true });
writeFileSync(join(HW, 'lib/CarRadar.kicad_sym'), customLib);

// ───────────── libraries (pruned to the parts used, hidden pins made explicit) ─────────────
function libraryFor(parts) {
  const want = new Map();
  for (const p of parts) { const [lib, name] = p.sym.split(':'); if (lib !== 'OpenSch') { if (!want.has(lib)) want.set(lib, new Set()); want.get(lib).add(name); } }
  const libs = [];
  for (const [lib, names] of want) {
    const file = lib === 'CarRadar' ? join(HW, 'lib/CarRadar.kicad_sym') : join(KICAD, 'symbols', lib + '.kicad_sym');
    const L = importKicadSymbolLibrary(readFileSync(file, 'utf8'), lib);
    const parts2 = {};
    for (const n of names) {
      const lp = L.parts[n]; if (!lp) throw new Error(`symbol ${lib}:${n} not found`);
      // hidden pins become ordinary (stacked) pins: no implicit global nets like "AGND"/"AVDD"
      for (const u of lp.units) for (const v of [u.normal, u.convert].filter(Boolean)) for (const pin of v.pins) { delete pin.hidden; delete pin.net; }
      parts2[n] = lp;
    }
    libs.push({ name: lib, parts: parts2 });
  }
  return libs;
}

// ───────────── schematic ─────────────
const GRID = 50;
const snap = (v) => Math.round(v / GRID) * GRID;
const DIR = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] };
const STUB = 100;

function buildSchematic(name, parts, pageNames, outDir) {
  const d = newDesign(name);
  const basic = basicLibrary();
  d.libraries.push(basic, ...libraryFor(parts));
  const sch = d.schematics[0];
  sch.pages = pageNames.map((n) => newPage(n, 'A2'));
  const libPartOf = (p) => { const [lib, n] = p.sym.split(':'); return d.libraries.find((l) => l.name === lib).parts[n]; };
  const errors = [];
  const cursor = Object.fromEntries(pageNames.map((n) => [n, { x: 900, y: 1300, rowH: 0 }]));
  const { w: PW, h: PH } = PAGE_SIZES.A2;
  let overflowPages = 0;

  for (const spec of parts) {
    const lp = libPartOf(spec); const unit = spec.unit ?? 0;
    const view = lp.units[Math.min(unit, lp.units.length - 1)].normal;
    // footprint of the placed symbol incl. stubs and label text
    const xs = [], ys = [];
    for (const pin of view.pins) {
      const net = spec.pins?.[pin.number] ?? '';
      const [dx, dy] = DIR[pin.orient]; const lab = 60 * Math.max(3, net.length) + 120;
      xs.push(pin.x, pin.x + dx * (STUB + (dx ? lab : 0))); ys.push(pin.y, pin.y + dy * (STUB + (dy ? 250 : 0)));
    }
    for (const g of view.graphics) for (const q of g.pts ?? (g.c ? [g.c] : g.x1 !== undefined ? [{ x: g.x1, y: g.y1 }, { x: g.x2, y: g.y2 }] : [])) { xs.push(q.x); ys.push(q.y); }
    const bx0 = Math.min(...xs) - 150, bx1 = Math.max(...xs) + 150, by0 = Math.min(...ys) - 250, by1 = Math.max(...ys) + 250;
    let c = cursor[spec.page]; if (!c) throw new Error(`${spec.ref}: unknown page ${spec.page}`);
    if (c.x + (bx1 - bx0) > PW - 600) { c.x = 900; c.y += c.rowH + 200; c.rowH = 0; }
    if (c.y + (by1 - by0) > PH - 1500) {   // page full: continue on a new page
      const np = `${spec.page}_${++overflowPages}`; sch.pages.push(newPage(np, 'A2')); cursor[np] = { x: 900, y: 1300, rowH: 0 };
      for (const q of parts) if (q.page === spec.page && parts.indexOf(q) >= parts.indexOf(spec)) q.page = np;
      c = cursor[np];
    }
    const x = snap(c.x - bx0), y = snap(c.y - by0);
    c.x += bx1 - bx0 + 100; c.rowH = Math.max(c.rowH, by1 - by0);
    const page = sch.pages.find((p) => p.name === spec.page);
    const props = { Value: spec.value ?? lp.props.Value ?? '', 'PCB Footprint': spec.fp ?? '' };
    if (spec.mpn) props.MPN = spec.mpn; if (spec.note) props.Note = spec.note;
    const pi = { id: nid(d), lib: spec.sym.split(':')[0], part: lp.name, unit, ref: spec.ref, x, y, rot: 0, props, shownProps: ['Reference', 'Value'] };
    page.parts.push(pi);

    // connections
    const placed = instPins(d, pi);
    const byLoc = new Map();
    for (const { pin, at } of placed) { const k = `${at.x},${at.y}`; if (!byLoc.has(k)) byLoc.set(k, []); byLoc.get(k).push({ pin, at }); }
    const known = new Set(placed.map((q) => q.pin.number));
    for (const n of [...Object.keys(spec.pins ?? {}), ...(spec.nc ?? [])]) if (!known.has(n)) errors.push(`${spec.ref}${spec.unit !== undefined ? '.' + spec.unit : ''}: pin ${n} is not on this symbol unit`);
    for (const group of byLoc.values()) {
      const nets = [...new Set(group.map((g) => spec.pins?.[g.pin.number]).filter(Boolean))];
      const isNc = group.every((g) => spec.nc?.includes(g.pin.number) || (!spec.pins?.[g.pin.number] && nets.length));
      if (nets.length > 1) { errors.push(`${spec.ref}: stacked pins ${group.map((g) => g.pin.number)} have different nets ${nets}`); continue; }
      const { pin, at } = group[0];
      if (!nets.length) {
        if (group.every((g) => spec.nc?.includes(g.pin.number))) page.noConnects.push({ id: nid(d), at: { ...at } });
        else errors.push(`${spec.ref}: pin ${group.map((g) => `${g.pin.number}(${g.pin.name})`).join('/')} has no net and is not marked nc`);
        continue;
      }
      void isNc;
      const net = nets[0]; const [dx, dy] = DIR[pin.orient];
      const end = { x: at.x + dx * STUB, y: at.y + dy * STUB };
      const wid = nid(d); page.wires.push({ id: wid, pts: [{ ...at }, end] });
      if (net === 'GND') page.globals.push({ id: nid(d), net: 'GND', at: end, style: 'ground', rot: 0 });
      else page.aliases.push({ id: nid(d), name: net, at: end, wire: wid });
    }
  }
  if (errors.length) { console.error('Design errors:\n  ' + errors.join('\n  ')); process.exit(1); }
  for (const p of sch.pages) p.title = { Title: `${name} - ${p.name}`, Revision: 'A', Date: new Date().toISOString().slice(0, 10), Company: 'PaintScope 240 GHz radar' };
  const file = join(outDir, `${name}.opensch.json`);
  writeFileSync(file, JSON.stringify(d));
  return file;
}

// ───────────── footprints ─────────────
let fpIndex;
function footprintFile(name) {
  if (!fpIndex) {
    fpIndex = new Map();
    const root = join(KICAD, 'footprints');
    for (const lib of readdirSync(root)) if (lib.endsWith('.pretty')) for (const f of readdirSync(join(root, lib))) if (f.endsWith('.kicad_mod')) { const n = f.slice(0, -10); if (!fpIndex.has(n)) fpIndex.set(n, join(root, lib, f)); }
  }
  const f = fpIndex.get(name); if (!f) throw new Error(`footprint ${name} not found in KiCad libraries`);
  return sanitizeFootprint(name, f);
}

// The OpenPCB KiCad importer numbers pads that have an empty pad number ("") sequentially, so paste-only
// sub-pads of exposed pads and unnumbered mechanical holes collide with real pins (1, 2, 3 ...).
// Work around it on a copy: drop pads without copper, give unnumbered copper/NPTH pads unique names.
function sanitizeFootprint(name, file) {
  const text = readFileSync(file, 'utf8');
  let out = '', i = 0, np = 0, changed = false;
  while (true) {
    const k = text.indexOf('(pad ', i);
    if (k < 0) { out += text.slice(i); break; }
    out += text.slice(i, k);
    let depth = 0, e = k;
    for (; e < text.length; e++) { if (text[e] === '(') depth++; else if (text[e] === ')' && --depth === 0) break; }
    let block = text.slice(k, e + 1);
    i = e + 1;
    const m = block.match(/^\(pad\s+"([^"]*)"\s+(\S+)/);
    if (m && m[1] === '') {
      const layers = (block.match(/\(layers\s+([^)]*)\)/) || [, ''])[1];
      const copper = /Cu/.test(layers);
      changed = true;
      if (!copper && m[2] !== 'np_thru_hole') continue;          // paste / mask only: no copper, drop
      block = block.replace(/^\(pad\s+""/, `(pad "~${++np}"`);
      if (m[2] === 'np_thru_hole') {
        // the router keeps only copper clearance (0.13) from a pad outline: grow the copper-less NPTH outline to
        // drill + 2 x 0.12 so routed copper also keeps the 0.25 mm hole-to-copper rule
        const dr = block.match(/\(drill\s+([\d.]+)/);
        if (dr) { const s = (+dr[1] + 0.24).toFixed(3); block = block.replace(/\(size\s+[\d.]+\s+[\d.]+\)/, `(size ${s} ${s})`); }
      }
    }
    out += block;
  }
  if (!changed) return file;
  const dir = join(HW, 'lib', 'footprints_sanitized');
  mkdirSync(dir, { recursive: true });
  const dst = join(dir, `${name}.kicad_mod`);
  writeFileSync(dst, out);
  return dst;
}

// ───────────── placement: every free part goes to the nearest free spot around its anchor IC ─────────────
const HDI_VIAS = ['0.25:0.1:F.Cu:In1.Cu', '0.25:0.1:In2.Cu:B.Cu', '0.45:0.2:In1.Cu:In2.Cu'];   // buried via keeps a 0.125 ring: no via clearance penalty
const POWER_NETS = new Set(['GND', '3V3_DIG', '3V3_ANA', '3V3_RF', '3V3_PLL', '3V3', 'VPRE', 'VSYS', 'VBUS', 'VBAT', 'BAT_N', 'VCM']);
function placeNearAnchors(board, cfg, parts, keepouts, outDir) {
  const p = JSON.parse(readFileSync(board, 'utf8'));
  const half = (c, rot = c.rot) => {
    const f = p.footprints[c.footprint]; let hx = f.body.w / 2, hy = f.body.h / 2;
    for (const q of f.pads) { hx = Math.max(hx, Math.abs(q.x) + q.w / 2); hy = Math.max(hy, Math.abs(q.y) + q.h / 2); }
    return ((rot % 180) + 180) % 180 === 90 ? [hy, hx] : [hx, hy];
  };
  const isTh = (c) => p.footprints[c.footprint].pads.some((q) => q.th);
  const comp = new Map(p.components.map((c) => [c.ref, c]));
  const netsOf = new Map();
  for (const n of p.nets) for (const pin of n.pins) { const ref = pin.slice(0, pin.lastIndexOf('-')); if (!netsOf.has(ref)) netsOf.set(ref, new Set()); netsOf.get(ref).add(n.name); }
  const specOf = new Map(); for (const s of parts) if (!specOf.has(s.ref)) specOf.set(s.ref, s);
  const fixed = new Set([...parts.filter((s) => s.pcb).map((s) => s.ref), ...p.components.filter((c) => /^MH\d/.test(c.ref)).map((c) => c.ref)]);
  const occ = [];
  const addOcc = (c) => { const [hx, hy] = half(c); occ.push({ side: isTh(c) ? 'both' : c.side, x0: c.x - hx, y0: c.y - hy, x1: c.x + hx, y1: c.y + hy, ref: c.ref }); };
  for (const r of fixed) addOcc(comp.get(r));
  const blocks = keepouts.map(([side, x0, y0, x1, y1]) => ({ side, x0, y0, x1, y1, ref: 'keepout' }));
  const M = 0.3;
  const free = (side, x, y, hx, hy) => {
    if (x - hx < 0.5 || y - hy < 0.5 || x + hx > cfg.width - 0.5 || y + hy > cfg.height - 0.5) return false;
    for (const o of [...occ, ...blocks]) if ((o.side === side || o.side === 'both') && x - hx - M < o.x1 && x + hx + M > o.x0 && y - hy - M < o.y1 && y + hy + M > o.y0) return false;
    return true;
  };
  // ── pin-aware placement ──
  // Every passive goes to the escape point of the pin it connects to (pad + outward normal), not to the first free
  // spot around its anchor IC. Parts on signal nets are placed first, so the pins' fan-out area is theirs; decouplers
  // (power nets only) follow, each to the least-served power pin of its IC.
  const pinNet = new Map(); for (const n of p.nets) for (const pin of n.pins) pinNet.set(pin, n.name);
  const padWorld = (c, q) => {
    const a = (c.rot * Math.PI) / 180; let x = q.x * Math.cos(a) - q.y * Math.sin(a); const y = q.x * Math.sin(a) + q.y * Math.cos(a);
    if (c.side === 'back') x = -x;
    return [c.x + x, c.y + y];
  };
  const padsOn = (c, nets) => p.footprints[c.footprint].pads.filter((q) => nets.has(pinNet.get(`${c.ref}-${q.id}`))).map((q) => {
    const [x, y] = padWorld(c, q); const dx = x - c.x, dy = y - c.y;
    const rot90 = ((c.rot % 180) + 180) % 180 === 90; const w = rot90 ? q.h : q.w, h = rot90 ? q.w : q.h;
    const horiz = Math.abs(dx) >= Math.abs(dy);
    // outward normal of the pad's side, and the pad's half-extent along it
    return { x, y, nx: horiz ? Math.sign(dx) || 1 : 0, ny: horiz ? 0 : Math.sign(dy) || 1, ext: horiz ? w / 2 : h / 2, id: q.id, ref: c.ref, net: pinNet.get(`${c.ref}-${q.id}`) };
  });
  const placedRefs = new Set(fixed);
  const powerUse = new Map();
  const moves = [], report = { placed: 0, far: [], deferred: 0 };
  const lastFixedOf = new Map(); { let lf = null; for (const s of parts) { if (fixed.has(s.ref)) { if (Object.keys(s.pins ?? {}).length > 3) lf = s.ref; } else if (!lastFixedOf.has(s.ref)) lastFixedOf.set(s.ref, lf); } }   // owning IC = last fixed multi-pin part
  const signalNets = (ref) => new Set([...(netsOf.get(ref) ?? [])].filter((n) => !POWER_NETS.has(n)));
  const anchorFor = (s) => {
    if (s.near) return s.near;
    const mine = signalNets(s.ref); let best = 0, anchor = null;
    for (const r of fixed) { const k = [...mine].filter((n) => netsOf.get(r)?.has(n)).length; if (k > best) { best = k; anchor = r; } }
    return anchor ?? lastFixedOf.get(s.ref);
  };
  // target pads for a part: signal-net pads on fixed ICs (preferred) or on already placed passives; else power pins
  const targetsFor = (s, final) => {
    const mine = signalNets(s.ref);
    if (mine.size) {
      const onFixed = [], onPlaced = [];
      for (const r of placedRefs) {
        if (r === s.ref) continue; const rc = comp.get(r); const pads = padsOn(rc, mine);
        if (!pads.length) continue; (fixed.has(r) ? onFixed : onPlaced).push(...pads);
      }
      // a passive sits next to the IC it belongs to (`near`, else the IC listed before it in the design), not halfway
      // between two ICs on opposite sides of the board; other ICs only count when its own IC has no such pin
      for (const own of [s.near, lastFixedOf.get(s.ref)]) {
        const ownOnly = onFixed.filter((q) => q.ref === own); if (own && ownOnly.length) return ownOnly;
      }
      if (onFixed.length) return onFixed;
      if (onPlaced.length) return onPlaced;
      if (!final) return null;                                   // wait until a neighbour is placed
    }
    const a = comp.get(anchorFor(s)); if (!a) return [];
    const pw = new Set([...(netsOf.get(s.ref) ?? [])].filter((n) => POWER_NETS.has(n) && n !== 'GND'));
    const pads = padsOn(a, pw);
    if (!pads.length) return [{ x: a.x, y: a.y, nx: 0, ny: 0, ext: Math.max(...half(a)), ref: a.ref, id: '-', center: true }];
    pads.sort((u, v) => (powerUse.get(`${u.ref}-${u.id}`) ?? 0) - (powerUse.get(`${v.ref}-${v.id}`) ?? 0));
    const pick = pads[0]; powerUse.set(`${pick.ref}-${pick.id}`, (powerUse.get(`${pick.ref}-${pick.id}`) ?? 0) + 1);
    return [pick];
  };
  const placeOne = (s, tg) => {
    const c = comp.get(s.ref); const side = s.side ?? 'front'; c.side = side;
    let best = null;
    for (const rot of [0, 90]) {
      const [hx, hy] = half(c, rot);
      // goal: just outside each target pad, along its outward normal; weighted mean over all targets
      let gx = 0, gy = 0;
      for (const q of tg) {
        const off = q.center ? 0 : q.ext + 0.55 + (q.nx ? hx : hy);
        gx += q.x + q.nx * off; gy += q.y + q.ny * off;
      }
      gx /= tg.length; gy /= tg.length;
      const pref = tg.some((q) => q.nx) ? 0 : 90;                 // pads along the escape direction
      const pen = rot === pref ? 0 : 0.5;
      for (let r = 0; r < 30 && (!best || r + pen < best.cost); r += 0.15) {
        const n = r === 0 ? 1 : Math.max(8, Math.ceil((2 * Math.PI * r) / 0.15));
        for (let i = 0; i < n; i++) {
          const t = (2 * Math.PI * i) / n;
          const xs = Math.round((gx + Math.cos(t) * r) * 20) / 20, ys = Math.round((gy + Math.sin(t) * r) * 20) / 20;
          if (!free(side, xs, ys, hx, hy)) continue;
          const cost = Math.hypot(xs - gx, ys - gy) + pen;
          if (!best || cost < best.cost) best = { x: xs, y: ys, rot, cost, d: Math.hypot(xs - gx, ys - gy) };
        }
      }
    }
    if (!best) throw new Error(`no room for ${s.ref}`);
    // turn the part so that its pad on the target's net faces the target
    c.x = best.x; c.y = best.y; c.rot = best.rot;
    const tnets = new Set(tg.map((q) => q.net).filter(Boolean));
    const mineOnT = padsOn(c, tnets.size ? tnets : new Set([...(netsOf.get(s.ref) ?? [])].filter((n) => n !== 'GND')));
    if (mineOnT.length) {
      const dist = (cc) => Math.min(...padsOn(cc, new Set(mineOnT.map((q) => q.net))).map((m) => Math.min(...tg.map((q) => Math.hypot(m.x - q.x, m.y - q.y)))));
      const flipped = { ...c, rot: best.rot + 180 };
      if (dist(flipped) < dist(c) - 1e-6) c.rot = best.rot + 180;
    }
    addOcc(c); placedRefs.add(s.ref);
    if (best.d > 6) report.far.push(`${s.ref} ${best.d.toFixed(1)}mm from its pin`);
    moves.push(['move', s.ref, c.x, c.y, '--rot', c.rot, '--side', side]); report.placed++;
  };
  const todo = [];
  for (const s of parts) { if (fixed.has(s.ref)) continue; const c = comp.get(s.ref); if (!c || c.placedByUs) continue; c.placedByUs = true; todo.push(s); }
  const sig = todo.filter((s) => signalNets(s.ref).size), pwr = todo.filter((s) => !signalNets(s.ref).size);
  let queue = sig;
  for (let round = 0; round < 6 && queue.length; round++) {
    const next = [];
    for (const s of queue) { const tg = targetsFor(s, round === 5); if (tg === null) next.push(s); else placeOne(s, tg); }
    report.deferred += next.length; queue = next;
  }
  for (const s of queue) placeOne(s, targetsFor(s, true));
  for (const s of pwr) placeOne(s, targetsFor(s, true));
  const f = join(outDir, 'placement.json'); writeFileSync(f, JSON.stringify(moves.map((m) => m.map(String))));
  const r = cli('batch', board, f); if (r.ok === false) throw new Error('placement batch failed');
  return report;
}

// ───────────── board ─────────────
function buildBoard(cfg, parts, holes, schFile, outDir, keepouts = []) {
  const board = join(outDir, `${cfg.name}.openboard.json`);
  cli('new', board, '--name', cfg.name, '--layers', cfg.layers, '--width', cfg.width, '--height', cfg.height);
  const fps = [...new Set([...parts.map((p) => p.fp), 'MountingHole_2.2mm_M2', 'MountingHole_2.7mm_M2.5'])];
  for (let i = 0; i < fps.length; i += 25) cli('import-footprint', board, ...fps.slice(i, i + 25).map(footprintFile));
  const eco = cli('sch-to-board', schFile, board);
  if (eco.placeholders?.length || eco.missingPins?.length) { console.error('ECO problems', eco.placeholders, eco.missingPins); process.exit(1); }

  const rules = cfg.layers === 4 ? ['--width', 0.15, '--clearance', 0.13, '--via', 0.45, '--drill', 0.2] : ['--width', 0.2, '--clearance', 0.15, '--via', 0.5, '--drill', 0.25];
  const batch = [['rules', board, ...rules, '--edgeClearance', 0.3]];
  const seen = new Set(), locked = [], movable = [];
  for (const p of parts) {
    if (seen.has(p.ref)) continue; seen.add(p.ref);
    if (p.pcb) { batch.push(['move', board, p.ref, p.pcb[0], p.pcb[1], '--rot', p.pcb[2] ?? 0, '--side', p.side ?? 'front']); locked.push(p.ref); }
    else { if (p.side === 'back') batch.push(['move', board, p.ref, cfg.width / 2, cfg.height / 2, '--side', 'back']); movable.push(p.ref); }
  }
  holes.forEach(([x, y], i) => { batch.push(['add', board, cfg.layers === 4 ? 'MountingHole_2.7mm_M2.5' : 'MountingHole_2.2mm_M2', `MH${i + 1}`, x, y]); locked.push(`MH${i + 1}`); });
  const bfile = join(outDir, 'commands.json');
  writeFileSync(bfile, JSON.stringify(batch.map((a) => a.slice(0, 1).concat(a.slice(2)).map(String))));
  const br = cli('batch', board, bfile);
  if (br.ok === false) { console.error(br); process.exit(1); }
  if (cfg.layers === 4) {
    // HDI stackup (1-2-1): In1.Cu is a solid GND plane (unbroken reference under the RF/IF), In2.Cu stays a signal
    // layer with a 3V3_DIG pour. Laser microvias join each outer layer to its neighbour, a mechanical buried via joins
    // the two inner layers; the router uses the shortest span that works and a through via only as a last resort.
    const pj = JSON.parse(readFileSync(board, 'utf8'));
    pj.layers.find((l) => l.name === 'In1.Cu').type = 'power';
    writeFileSync(board, JSON.stringify(pj));
    cli('rules', board, '--clear-via-types', '--via-type', HDI_VIAS.join(','), '--minMicroviaDiameter', 0.25, '--minMicroviaDrill', 0.1);
  }

  const pl = placeNearAnchors(board, cfg, parts, keepouts, outDir);
  console.log('placement', JSON.stringify(pl));
  // ground planes
  const W = cfg.width, H = cfg.height;
  const layers = cfg.layers === 4 ? ['F.Cu', 'In1.Cu', 'B.Cu'] : ['F.Cu', 'B.Cu'];
  for (const l of layers) cli('zone', board, 'GND', l, 0.3, 0.3, W - 0.3, H - 0.3);
  if (cfg.layers === 4) cli('zone', board, '3V3_DIG', 'In2.Cu', 0.3, 0.3, W - 0.3, H - 0.3);
  cli('render', board, join(outDir, `${cfg.name}-placement.svg`), '--width', 1600);
  if (cfg.finePitch?.length) {
    const fine = new Set();
    for (const r of cfg.finePitch) for (const s of parts.filter((q) => q.ref === r)) for (const n of Object.values(s.pins)) if (!POWER_NETS.has(n)) fine.add(n);
    // 0.1 mm track leaves a 0.4 mm-pitch pad straight out with 0.225 mm to the neighbour pad: normal clearance holds
    cli('class', board, 'FINE_PITCH', '--nets', [...fine].join(','), '--width', 0.1, '--clearance', 0.14);
  }
  for (const [net, c] of Object.entries(cfg.netClearance ?? {})) cli('class', board, `CLR_${net}`, '--nets', net, '--clearance', c);
  if (cfg.routeKeepouts?.length) {
    const pj = JSON.parse(readFileSync(board, 'utf8'));
    for (const [layer, x1, y1, x2, y2] of cfg.routeKeepouts) pj.keepouts.push({ id: pj.nextId++, layer, kind: 'keepout', rect: { x1, y1, x2, y2 } });
    writeFileSync(board, JSON.stringify(pj));
  }
  if (!ROUTE) return board;
  // route with a 0.02 mm margin over the DRC clearance: the router snaps to a grid and lands up to 0.01 mm short,
  // and the extra margin also keeps via holes >= 0.25 mm from neighbouring copper. DRC then runs at the real rules.
  const margin = rules.slice(); margin[3] = +(margin[3] + 0.02).toFixed(2);
  cli('rules', board, ...margin, '--edgeClearance', 0.3);
  const rt = cli('route', board, '--passes', 30, '--log', join(outDir, 'route.log'));
  console.log('route', JSON.stringify(rt).slice(0, 400));
  cli('rules', board, ...rules, '--edgeClearance', 0.3);
  postRoute(board, cfg);
  return board;
}

function outputs(board, cfg, schFile, outDir) {
  const res = {};
  res.erc = cli('sch-erc', schFile); writeFileSync(join(outDir, 'erc.json'), JSON.stringify(res.erc, null, 1));
  cli('sch-pdf', schFile, join(outDir, `${cfg.name}-schematic.pdf`));
  cli('sch-bom', schFile, join(outDir, `${cfg.name}-bom.csv`));
  cli('sch-netlist', schFile, join(outDir, `${cfg.name}.net`), '--format', 'kicad');
  res.drc = cli('drc', board); writeFileSync(join(outDir, 'drc.json'), JSON.stringify(res.drc, null, 1));
  res.rats = cli('ratsnest', board);
  cli('render', board, join(outDir, `${cfg.name}-routed.svg`), '--width', 1800);
  cli('gerber', board, join(outDir, 'gerber'), '--zip', '--name', cfg.name);
  cli('assembly', board, join(outDir, 'assembly'), '--name', cfg.name);
  cli('export-step', board, join(outDir, `${cfg.name}.step`), '--thickness', 1.6);
  cli('export-pdf', board, join(outDir, `${cfg.name}-layout.pdf`));
  return res;
}

// after routing: drop the router's out-and-back pad-entry stubs (pad -> point -> same pad: no connectivity, and the
// turning point can sit closer than the clearance to the neighbouring pad), then waive the "open" between pads that
// the part joins internally (tact-switch contacts 1-1 / 2-2) instead of laying copper across the channel between them
function postRoute(board, cfg) {
  // solder mask: 0 expansion (KiCad 7+ default, the fab adds its own). With 0.05 mm the dam between 0.4-0.5 mm-pitch
  // pads shrinks to 0.04-0.08 mm, under the 0.1 mm minimum; with 0 it is >= 0.15 mm.
  cli('rules', board, '--maskExpansion', 0);
  const pj = JSON.parse(readFileSync(board, 'utf8'));
  const n0 = pj.traces.length;
  pj.traces = pj.traces.filter((tr) => {
    const a = tr.points[0], z = tr.points[tr.points.length - 1];
    return !(tr.points.length <= 3 && Math.hypot(a.x - z.x, a.y - z.y) < 1e-6);
  });
  writeFileSync(board, JSON.stringify(pj));
  console.log('postRoute: removed', n0 - pj.traces.length, 'stub traces');
  // dead pour copper: islands no pad/trace/via of the pour's net touches are covered with voids (islands.mjs)
  const isl = spawnSync(process.execPath, [join(HERE, 'islands.mjs'), board, OPENPCB], { encoding: 'utf8' }).stdout ?? '';
  console.log('postRoute: pours', isl.trim().split('\n').pop());
  if (!cfg.bridgeNets?.length) return;
  cli('waive', board, '--clear');
  const drc = cli('drc', board);
  for (const it of drc.items ?? []) {
    const m = it.kind === 'unconnected' && it.message.match(/net (\S+): open connection/);
    if (m && cfg.bridgeNets.includes(m[1])) { cli('waive', board, '--kind', 'unconnected', '--match', it.message); console.log('waived', it.message); }
  }
}

function run(cfg, parts, pages, holes, keepouts = []) {
  const outDir = join(HW, 'out', cfg.name); mkdirSync(outDir, { recursive: true });
  const work = parts.map((p) => ({ ...p }));
  const schFile = buildSchematic(cfg.name, work, pages, outDir);
  console.log(`[${cfg.name}] schematic ${schFile}`);
  let board;
  if (POST_ONLY) { board = join(outDir, `${cfg.name}.openboard.json`); postRoute(board, cfg); }   // reuse the routed board
  else board = buildBoard(cfg, work, holes, schFile, outDir, keepouts);
  const r = outputs(board, cfg, schFile, outDir);
  const summary = { board: cfg.name, erc: { errors: r.erc.errors, warnings: r.erc.warnings, summary: r.erc.summary }, drc: { ok: r.drc.ok, violations: r.drc.violations ?? r.drc.count, summary: r.drc.summary }, unrouted: Array.isArray(r.rats.unrouted) ? r.rats.unrouted.length : r.rats.unrouted ?? r.rats.count };
  writeFileSync(join(outDir, 'summary.json'), JSON.stringify(summary, null, 1));
  console.log(JSON.stringify(summary));
}

const only = process.argv.find((a) => a.startsWith('--only='))?.slice(7);
if (!only || only === 'main') run(D.BOARD, D.parts, D.PAGES, D.holes, D.keepouts);
if (!only || only === 'encoder') run(D.ENCODER.board, D.ENCODER.parts, ['ENCODER'], D.ENCODER.holes);
