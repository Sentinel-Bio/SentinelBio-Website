<script lang="ts">
  /**
   * Radial tree of life (Hillis-style): every lineage ends on one outer circle, branches are
   * coloured by major clade, and the main clades are named around the rim.
   *
   * Built to stay smooth on old hardware even with ~800,000 species. The browser never holds the
   * whole tree: it loads a small *skeleton* (the top of the tree, big groups left as collapsed
   * wedges) and fetches a group's *tile* only when that group is big enough on screen to be worth
   * drawing; tiles far from the view are dropped again. Everything is drawn on one canvas, with
   * off-screen parts skipped. See backend/app/taxpack.
   *
   * Click a branch to select it: its subtree stays highlighted, the view glides to it and an info
   * window describes it. Ctrl/⌘ + scroll or the buttons zoom smoothly, drag pans, Esc clears.
   */
  import { onMount } from 'svelte';
  import { select, zoom, zoomIdentity, interpolateZoom } from 'd3';
  import type { ZoomBehavior, ZoomTransform } from 'd3';
  import { PUBLIC_BACKEND_URL } from '$env/static/public';
  import { AllNodesSource, type PositionedNode, type TreeDataSource } from './treeSource';

  let {
    onSelect = () => {},
    height = 760,
    source = new AllNodesSource()
  }: {
    /** Called when the user asks to open a taxon's own page from the info window. */
    onSelect?: (node: { taxid: number | null; name: string }) => void;
    height?: number;
    /** Used only when no tree pack has been built (small trees straight from the database). */
    source?: TreeDataSource;
  } = $props();

  // ── Data model ───────────────────────────────────────────────────────────
  const FLAG_PAGE = 1; // the taxon has a species page
  const FLAG_STUB = 2; // collapsed group whose subtree lives in a tile
  const FLAG_SYNTHETIC = 4; // a grouping added for the two-domain tree, not an NCBI taxon

  /** One taxon, as stored in the pack. Persistent while its tile stays loaded. */
  interface Rec {
    taxid: number;
    name: string;
    rank: string | null;
    leaves: number; // species below
    lo: number; // index of the first species below, among all species
    h: number; // height above the tips
    flags: number;
    common?: string;
    /** Single-child ancestors folded into this node (a lineage with no split). */
    via: { name: string; rank: string | null }[];
    parent: Rec | null;
    kids: Rec[];
    stub: boolean;
    tile: 'idle' | 'loading' | 'loaded' | 'failed';
    tileRecs?: Rec[];
    seen: number; // last time it was on screen (for dropping old tiles)
    label?: string; // named on the rim
    hueGroup?: boolean; // starts a colour group
    grp: Rec | null; // the colour group it belongs to
    gi?: number; // group index (groups only)
  }
  /** A Rec placed on the circle for the current set of loaded tiles. Rebuilt on every change. */
  interface Item {
    d: Rec;
    kids: Item[];
    parent: Item | null;
    idx: number; // pre-order index; items[idx..end] is the subtree
    end: number;
    theta: number;
    r: number; // 0..1
    px: number;
    py: number;
    thMin: number;
    thMax: number;
    a0: number; // angular extent of the arc joining the children
    a1: number;
    hueT: number | null;
    collapsed: boolean; // a stub whose tile is not loaded: drawn as a wedge
    cc: boolean; // collapsed for now because its slice of the rim is too small on screen
    vis: number; // frame in which it was last part of the visible cut
    depth: number; // levels below the centre of the tree (the centre is 0)
    leaf: boolean;
  }
  type Summary =
    | { status: 'idle' | 'loading' | 'none' }
    | { status: 'ok'; extract: string; url?: string; image?: string };
  type Cols = {
    t: number[]; p: number[]; k: number[]; n: number[]; s: number[]; h: number[]; f: number[]; nm: string[];
    cm?: Record<string, string>; v?: Record<string, string>;
  };
  type Hit = { name: string; taxid: number; target: number; tile: number; n: number; rank: string };

  const LABEL_RANK_PREFERENCE = [['phylum'], ['class'], ['order'], ['family']];
  const MIN_CLADE_SHARE = 0.015;
  const DOMINANT_SHARE = 0.3; // a clade holding more than this is split into its sub-groups
  const SPLIT_LABEL_SHARE = 0.01;
  const LEFTOVER_RANKS = ['phylum', 'class', 'subclass', 'superorder', 'order', 'suborder', 'family'];
  const NEXT_RANKS: Record<string, string[]> = {
    phylum: ['class', 'order'], class: ['order', 'family'], subclass: ['order'], superorder: ['order'],
    order: ['family', 'genus'], suborder: ['family'], family: ['genus']
  };
  const MIN_K = 0.6;
  const MAX_K = 8000; // deep zoom: single species of an 800k-species tree
  const PANEL_W = 460; // keep in sync with .panel width in the styles below
  const MAX_LOADED_TILES = 24; // ~70k nodes at most: bounded for weak machines
  const MAX_LOADS_AT_ONCE = 4;
  // Angles are shared out by species^0.35, not species: otherwise a few huge groups swallow the circle
  // and small ones (Archaea, Bacteria) shrink to invisible slivers.
  const SPAN_WEIGHT = 0.35;
  // Clicking a group larger than this re-draws the tree with that group at the centre; smaller
  // groups are simply zoomed to (the tree is not rebuilt any further).
  const REROOT_LEAVES = 2500;
  // Progressive disclosure: a group opens into its sub-groups only once its slice of the rim is at
  // least this long on screen, so the first view is just the big parents (the two domains and their
  // largest branches) and each zoom step goes one level further in.
  const expandPx = () => Math.max(420, h * 0.8);
  const LABEL_PX = 56; // a collapsed group at least this long gets its name on the rim

  // Ranks and totals from the pack manifest (or derived, for the small-tree fallback).
  let ranks: string[] = [];
  let version = '';
  let N = 1; // species in the whole tree
  let H = 1; // height of the root
  let usingPack = $state(false);

  const byTaxid = new Map<number, Rec>();

  function parseVia(v: string | undefined): Rec['via'] {
    if (!v) return [];
    return v.split('|').map((x) => {
      const i = x.lastIndexOf('~');
      return { name: x.slice(0, i), rank: ranks[Number(x.slice(i + 1))] ?? null };
    });
  }

  /** Turn one pack file into records. A tile's first node *is* the stub it replaces. */
  function ingest(c: Cols, base: Rec | null): Rec[] {
    const recs: Rec[] = new Array(c.t.length);
    for (let i = 0; i < c.t.length; i++) {
      let r: Rec;
      if (i === 0 && base) {
        r = base;
      } else {
        r = {
          taxid: c.t[i], name: c.nm[i], rank: ranks[c.k[i]] ?? null, leaves: c.n[i], lo: c.s[i], h: c.h[i],
          flags: c.f[i], common: c.cm?.[i], via: parseVia(c.v?.[i]), parent: null, kids: [],
          stub: !!(c.f[i] & FLAG_STUB), tile: 'idle', seen: 0, grp: base ? base.grp : null
        };
        byTaxid.set(r.taxid, r);
      }
      recs[i] = r;
      const p = c.p[i];
      if (p >= 0) { r.parent = recs[p]; recs[p].kids.push(r); }
    }
    return recs;
  }

  /** Small trees (no pack built): turn the database's positioned nodes into the same records. */
  function fromNodes(nodes: PositionedNode[]): Rec | null {
    const all = nodes.map((n): Rec => ({
      taxid: n.taxid ?? -1, name: n.name, rank: n.rank, leaves: Math.max(1, n.leaf_count), lo: 0, h: 0,
      flags: n.taxid != null ? FLAG_PAGE : 0, via: [], parent: null, kids: [], stub: false, tile: 'idle', seen: 0, grp: null
    }));
    const order = new Map<Rec, number>();
    const by = new Map<number, Rec>();
    nodes.forEach((n, i) => { order.set(all[i], n.y); if (n.taxid != null) by.set(n.taxid, all[i]); });
    const roots: Rec[] = [];
    nodes.forEach((n, i) => {
      const p = n.parent_taxid != null ? by.get(n.parent_taxid) : undefined;
      if (p && p !== all[i]) { p.kids.push(all[i]); all[i].parent = p; } else roots.push(all[i]);
    });
    if (!roots.length) return null;
    let root = roots[0];
    if (roots.length > 1) {
      root = { taxid: -1, name: 'Life', rank: null, leaves: roots.reduce((s, r) => s + r.leaves, 0), lo: 0, h: 0, flags: 0, via: [], parent: null, kids: roots, stub: false, tile: 'idle', seen: 0, grp: null };
      roots.forEach((r) => (r.parent = root));
    }
    // fold single-child chains, order siblings, then number (h and lo) like the pack builder does
    const fold = (t: Rec): Rec => {
      while (t.kids.length === 1) {
        const c = t.kids[0];
        c.via = [...t.via, { name: t.name, rank: t.rank }];
        c.parent = t.parent;
        t = c;
      }
      t.kids = t.kids.map(fold);
      t.kids.forEach((k) => (k.parent = t));
      return t;
    };
    root = fold(root);
    root.parent = null;
    const number = (t: Rec, lo: number) => {
      t.kids.sort((a, b) => (order.get(a) ?? 0) - (order.get(b) ?? 0));
      t.lo = lo;
      let cur = lo, hmax = -1;
      for (const k of t.kids) { number(k, cur); cur += k.leaves; hmax = Math.max(hmax, k.h); }
      t.h = t.kids.length ? hmax + 1 : 0;
      if (t.kids.length) t.leaves = cur - lo;
    };
    number(root, 0);
    const reg = (t: Rec) => { byTaxid.set(t.taxid, t); t.kids.forEach(reg); };
    reg(root);
    return root;
  }

  // ── Colour groups ────────────────────────────────────────────────────────
  /** Choose the clades to name on the rim (and colour): first taxa of a recognisable rank on each path. */
  function pickClades(root: Rec): Rec[] {
    const total = root.leaves;
    const walk = (t: Rec, rs: string[], out: Rec[]) => {
      if (t.rank && rs.includes(t.rank) && t.leaves >= MIN_CLADE_SHARE * total) { out.push(t); return; }
      t.kids.forEach((k) => walk(k, rs, out));
    };
    let chosen: Rec[] = [];
    for (const rs of LABEL_RANK_PREFERENCE) {
      const out: Rec[] = [];
      walk(root, rs, out);
      const covered = out.reduce((s, t) => s + t.leaves, 0);
      if (out.length >= 5 && out.length <= 18 && covered >= 0.8 * total) { chosen = out; break; }
    }
    if (!chosen.length) {
      // Unknown rank structure: split the biggest branching group until we have ~10 clades.
      let front = [root];
      while (front.length < 10) {
        const splittable = front.filter((t) => t.kids.length > 1);
        if (!splittable.length) break;
        const big = splittable.reduce((a, b) => (b.leaves > a.leaves ? b : a));
        front = front.filter((t) => t !== big).concat(big.kids);
      }
      chosen = front.filter((t) => t.leaves >= MIN_CLADE_SHARE * total);
    }
    // One huge group would become a single colour block: split it into its orders/families, again
    // and again while a part is still dominant.
    const split = (t: Rec, labelled: boolean, depth: number): { t: Rec; labelled: boolean }[] => {
      if (t.leaves <= DOMINANT_SHARE * total || depth > 3) return [{ t, labelled }];
      for (const rank of NEXT_RANKS[t.rank ?? 'class'] ?? ['order']) {
        const parts: Rec[] = [];
        const dive = (n: Rec) => { if (n.rank === rank) parts.push(n); else n.kids.forEach(dive); };
        t.kids.forEach(dive);
        const covered = parts.reduce((sum, p) => sum + p.leaves, 0);
        if (parts.length >= 4 && covered >= 0.7 * t.leaves) {
          return parts.flatMap((p) => split(p, p.leaves >= SPLIT_LABEL_SHARE * total, depth + 1));
        }
      }
      return [{ t, labelled }];
    };
    const groups = chosen.flatMap((t) => split(t, true, 0));
    for (const g of groups) { g.t.hueGroup = true; if (g.labelled) g.t.label = g.t.name; }

    // Branches left over (e.g. many small orders) still get their own colour, so no part of the ring
    // looks like an unexplained grey block; they are named when selected.
    const covered = new Map<Rec, boolean>();
    const mark = (t: Rec): boolean => {
      let c = !!t.hueGroup;
      for (const k of t.kids) c = mark(k) || c;
      covered.set(t, c);
      return c;
    };
    mark(root);
    const fill = (t: Rec) => {
      if (!covered.get(t) && t.rank && LEFTOVER_RANKS.includes(t.rank) && t.leaves >= 0.003 * total) { t.hueGroup = true; return; }
      t.kids.forEach(fill);
    };
    fill(root);

    // Number the groups in the order they sit on the ring; every record inherits its group.
    const list: Rec[] = [];
    const assign = (t: Rec, g: Rec | null) => {
      if (t.hueGroup) { g = t; list.push(t); }
      t.grp = g;
      t.kids.forEach((k) => assign(k, g));
    };
    assign(root, null);
    list.sort((a, b) => a.lo - b.lo);
    list.forEach((g, i) => (g.gi = i));
    return list;
  }

  // ── State ────────────────────────────────────────────────────────────────
  let host: HTMLDivElement;
  let canvas: HTMLCanvasElement;
  let status = $state<'loading' | 'ready' | 'error' | 'empty'>('loading');
  let errorText = $state('');
  let nLeaves = $state(0);
  // Items are large cyclic objects: keep them out of Svelte's deep proxies.
  let hover = $state.raw<Item | null>(null);
  let selected = $state.raw<Item | null>(null);
  let summary = $state.raw<Summary>({ status: 'idle' });
  let imageFailed = $state.raw<Set<string>>(new Set());
  let tip = $state({ x: 0, y: 0 });
  let busyTiles = $state(0);
  // search
  let query = $state('');
  let hits = $state.raw<Hit[]>([]);
  let searching = $state(false);

  let items: Item[] = [];
  let itemOf = new Map<Rec, Item>();
  let groups: Rec[] = [];
  let cut: Item[] = []; // what is drawn now: the open part of the tree
  let stamp = 0;
  let width = 0;
  let h = 0;
  let dpr = 1;
  let dprCap = 2.5;
  let R = 1; // outer radius in px at zoom 1
  let tr: ZoomTransform = zoomIdentity;
  let zoomer: ZoomBehavior<HTMLCanvasElement, unknown> | null = null;
  let raf = 0;
  let root = $state.raw<Rec | null>(null); // the whole tree
  let view: Rec | null = null; // the group currently at the centre of the circle
  let viewRec = $state.raw<Rec | null>(null); // same, for the breadcrumb

  const TAU = Math.PI * 2;
  const GAP = 0.06; // radians left open at the start of the ring
  const THETA0 = -Math.PI / 2 + GAP / 2; // angle of the first species
  const SPAN = TAU - GAP;
  const wide = () => width >= 900;
  /** Camera that shows the whole circle, shifted left to make room for the info window when it is open. */
  const homeCam = (): Cam => ({ x: selected && wide() ? -(PANEL_W + 24) / 2 : 0, y: 0, k: 1 });

  /** Index of the first colour group that starts at or after species index `lo` (groups are sorted). */
  function firstGroupAt(lo: number): number {
    let a = 0, b = groups.length;
    while (a < b) { const m = (a + b) >> 1; if (groups[m].lo < lo) a = m + 1; else b = m; }
    return a;
  }

  /** Place the loaded records of the current view on the circle. Called whenever tiles come or go, on resize and on re-centring. */
  function assemble() {
    if (!view || !width) return;
    const keep = selected?.d;
    // Names sit at the sides, so they need horizontal room; the top and bottom need much less.
    const mx = width < 640 ? 70 : 150;
    const my = 52;
    R = Math.max(80, Math.min(width / 2 - mx, h / 2 - my));
    const weight = (leaves: number) => Math.pow(Math.max(1, leaves), SPAN_WEIGHT);

    items = [];
    itemOf = new Map();
    const stack: { rec: Rec; parent: Item | null; a: number; b: number }[] = [{ rec: view, parent: null, a: THETA0, b: THETA0 + SPAN }];
    // Pre-order walk. A node's slice of the circle is divided among its children by weight.
    while (stack.length) {
      const { rec, parent, a, b } = stack.pop()!;
      const it: Item = {
        d: rec, kids: [], parent, idx: items.length, end: 0, theta: (a + b) / 2, r: 1 - rec.h / H,
        px: 0, py: 0, thMin: a, thMax: b, a0: 0, a1: 0, hueT: null,
        collapsed: rec.stub && rec.kids.length === 0, cc: false, vis: -1, depth: parent ? parent.depth + 1 : 0, leaf: rec.kids.length === 0 && !rec.stub
      };
      items.push(it);
      itemOf.set(rec, it);
      if (parent) parent.kids.push(it);
      if (rec.kids.length) {
        let total = 0;
        for (const k of rec.kids) total += weight(k.leaves);
        const spans: [number, number][] = [];
        let cur = a;
        for (const k of rec.kids) { const w = (weight(k.leaves) / total) * (b - a); spans.push([cur, cur + w]); cur += w; }
        for (let i = rec.kids.length - 1; i >= 0; i--) stack.push({ rec: rec.kids[i], parent: it, a: spans[i][0], b: spans[i][1] });
      }
    }
    // Children are placed before their parent is finished: walk backwards for the subtree end,
    // the node's angle (midway between its first and last child) and its position.
    for (let i = items.length - 1; i >= 0; i--) {
      const it = items[i];
      it.end = it.kids.length ? it.kids[it.kids.length - 1].end : it.idx;
      if (it.kids.length) {
        it.a0 = it.kids[0].theta;
        it.a1 = it.kids[it.kids.length - 1].theta;
        it.theta = (it.a0 + it.a1) / 2;
      }
      it.px = Math.cos(it.theta) * it.r * R;
      it.py = Math.sin(it.theta) * it.r * R;
      const g = it.d.grp;
      if (g && g.gi != null) {
        const frac = ((it.d.lo + it.d.leaves / 2) - g.lo) / Math.max(1, g.leaves);
        it.hueT = g.gi / Math.max(1, groups.length) + (frac - 0.5) * 0.113;
      } else {
        // A parent of colour groups takes the average colour of the groups it spans.
        const i0 = firstGroupAt(it.d.lo), i1 = firstGroupAt(it.d.lo + it.d.leaves);
        if (i1 > i0) {
          let sum = 0;
          for (let j = i0; j < i1; j++) sum += groups[j].gi ?? 0;
          it.hueT = sum / (i1 - i0) / Math.max(1, groups.length);
        }
      }
    }
    selected = keep ? (itemOf.get(keep) ?? null) : null;
    hover = null;
  }

  // ── Tiles ────────────────────────────────────────────────────────────────
  const api = (path: string) => `${PUBLIC_BACKEND_URL}/api${path}`;

  async function loadTile(rec: Rec): Promise<boolean> {
    if (!usingPack || !rec.stub || rec.tile === 'loading' || rec.tile === 'loaded') return rec.tile === 'loaded';
    rec.tile = 'loading';
    busyTiles++;
    try {
      const r = await fetch(api(`/tree/pack/${version}/tiles/${rec.taxid}`));
      if (!r.ok) throw new Error(String(r.status));
      const cols = (await r.json()) as Cols;
      const recs = ingest(cols, rec);
      rec.tileRecs = recs.slice(1);
      rec.tile = 'loaded';
      rec.seen = performance.now();
      dropOldTiles();
      assemble();
      schedule();
      return true;
    } catch {
      rec.tile = 'failed';
      setTimeout(() => { if (rec.tile === 'failed') rec.tile = 'idle'; }, 8000);
      return false;
    } finally {
      busyTiles--;
      scheduleTiles();
    }
  }

  /** Keep memory bounded: drop the tiles that were on screen longest ago (never the selected one). */
  function dropOldTiles() {
    const loaded = [...byTaxid.values()].filter((r) => r.stub && r.tile === 'loaded');
    if (loaded.length <= MAX_LOADED_TILES) return;
    const pinned = new Set<Rec>();
    for (let a = selected?.d ?? null; a; a = a.parent) pinned.add(a);
    loaded.sort((a, b) => a.seen - b.seen);
    for (const stub of loaded.slice(0, loaded.length - MAX_LOADED_TILES)) {
      if (pinned.has(stub)) continue;
      stub.tileRecs?.forEach((r) => byTaxid.delete(r.taxid));
      stub.tileRecs = undefined;
      stub.kids = [];
      stub.tile = 'idle';
    }
  }

  /** The visible part of the circle, in the same coordinates as Item.px/py. */
  function viewRect() {
    const m = 24 / tr.k;
    return {
      x0: -tr.x / tr.k - width / 2 - m, x1: (width - tr.x) / tr.k - width / 2 + m,
      y0: -tr.y / tr.k - h / 2 - m, y1: (h - tr.y) / tr.k - h / 2 + m
    };
  }
  /** Is any of a wedge (a node out to the rim over its angular span) inside the rectangle? */
  function wedgeVisible(it: Item, v: ReturnType<typeof viewRect>): boolean {
    let x0 = it.px, x1 = it.px, y0 = it.py, y1 = it.py;
    const grow = (x: number, y: number) => { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; };
    const steps = 6;
    for (let i = 0; i <= steps; i++) {
      const a = it.thMin + ((it.thMax - it.thMin) * i) / steps;
      grow(Math.cos(a) * R, Math.sin(a) * R);
    }
    return !(x1 < v.x0 || x0 > v.x1 || y1 < v.y0 || y0 > v.y1);
  }

  let tileTimer = 0;
  /** Fetch the tiles whose groups have become big enough on screen; note which are in view. */
  function wantTiles() {
    tileTimer = 0;
    if (!usingPack || status !== 'ready') return;
    const v = viewRect();
    const now = performance.now();
    const want: { it: Item; arc: number }[] = [];
    for (const it of items) {
      const d = it.d;
      if (!d.stub || it.vis !== stamp) continue; // only groups that are currently showing
      if (d.tile === 'loaded') { if (wedgeVisible(it, v)) d.seen = now; continue; }
      if (d.tile !== 'idle') continue;
      const arc = slotPx(it, tr.k); // length of the group's slice of the rim, on screen
      if (!opensAt(it, tr.k) || arc < 0.08 * d.leaves) continue; // too small to open yet
      if (wedgeVisible(it, v)) want.push({ it, arc });
    }
    want.sort((a, b) => b.arc - a.arc);
    for (const w of want) {
      if (busyTiles >= MAX_LOADS_AT_ONCE) break;
      loadTile(w.it.d);
    }
  }
  const scheduleTiles = () => { if (!tileTimer) tileTimer = window.setTimeout(wantTiles, 90); };

  // ── Drawing ──────────────────────────────────────────────────────────────
  function themeColors() {
    const cs = getComputedStyle(host);
    const v = (n: string, f: string) => cs.getPropertyValue(n).trim() || f;
    const bg = v('--bg-base', '#15121c');
    const m = /^#?([0-9a-f]{6})$/i.exec(bg);
    let dark = true;
    if (m) {
      const n = parseInt(m[1], 16);
      dark = (0.2126 * (n >> 16) + 0.7152 * ((n >> 8) & 255) + 0.0722 * (n & 255)) / 255 < 0.5;
    }
    return {
      hueFrom: parseFloat(v('--tree-hue-from', '205')),
      hueSpan: parseFloat(v('--tree-hue-span', '300')),
      dark, bg, fg: v('--fg', '#e8e3d3'), muted: v('--fg-muted', '#a89f8c'), dim: v('--fg-dim', '#9a93aa'),
      display: v('--font-display', 'Georgia, serif'), mono: v('--font-mono', 'monospace')
    };
  }

  const colorOf = (it: Item, c: ReturnType<typeof themeColors>) =>
    it.hueT == null
      ? c.muted
      : `hsl(${(c.hueFrom + it.hueT * c.hueSpan + 360) % 360} ${c.dark ? 66 : 64}% ${c.dark ? 64 : 38}%)`;

  function toScreen(wx: number, wy: number): [number, number] {
    return [tr.x + tr.k * (width / 2 + wx), tr.y + tr.k * (h / 2 + wy)];
  }
  /** A point just outside the rim at angle `theta`, a fixed number of screen pixels out (at any zoom). */
  function rimPoint(theta: number, outPx: number): [number, number] {
    const [x, y] = toScreen(Math.cos(theta) * R, Math.sin(theta) * R);
    return [x + Math.cos(theta) * outPx, y + Math.sin(theta) * outPx];
  }

  let drawMs = 0; // smoothed cost of a frame, to notice slow machines
  const closed = (it: Item) => it.collapsed || it.cc;
  /** A node's slice of the rim, in pixels at zoom k. */
  const slotPx = (it: Item, k: number) => (it.thMax - it.thMin) * R * k;

  /**
   * Is a group big enough, as drawn right now, to be worth opening? Wide enough along the rim, or
   * (when zoomed far in) tall enough that its structure would show even though it is narrow.
   */
  /**
   * Levels shown below the centre at zoom k. At first just one (the groups directly under the
   * centre: the two domains for the whole tree); each doubling of the zoom reveals more. Once
   * well zoomed in, only size limits what is shown, so species are always reachable.
   */
  const levelsAt = (k: number) => (k >= 40 ? Infinity : 1 + Math.floor(1.3 * Math.log2(Math.max(1, k))));

  function opensAt(it: Item, k: number): boolean {
    if (it.depth >= levelsAt(k)) return false; // not yet: reveal one level at a time
    const rim = slotPx(it, k);
    const e = expandPx();
    if (rim >= e) return true;
    return rim >= 40 && (1 - it.r) * R * k >= 1.2 * e;
  }

  /** Which items are shown: walk from the root, skipping the inside of any group too small to open. */
  function computeCut(k: number) {
    stamp++;
    cut = [];
    for (let i = 0; i < items.length; ) {
      const it = items[i];
      it.vis = stamp;
      cut.push(it);
      if (it.kids.length && i > 0 && !opensAt(it, k)) { it.cc = true; i = it.end + 1; } else { it.cc = false; i++; }
    }
  }

  function draw() {
    raf = 0;
    if (!canvas || status !== 'ready') return;
    const t0 = performance.now();
    const ctx = canvas.getContext('2d')!;
    const c = themeColors();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const k = tr.k;
    ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * (tr.x + (k * width) / 2), dpr * (tr.y + (k * h) / 2));
    ctx.lineCap = 'round';
    // Lines get thicker as you zoom in, but never thicker than the gap between neighbouring species
    // (otherwise a crowded group turns into one solid block of colour).
    const baseLw = Math.min(2.6, 0.95 + 0.5 * Math.log2(Math.max(k, 1)));
    const sel = selected;
    // A selection stays highlighted; otherwise the branch under the pointer is previewed.
    const focus = sel ?? hover;
    const inFocus = (it: Item) => !!focus && it.idx >= focus.idx && it.idx <= focus.end;
    const alphaFor = (it: Item) => {
      if (!focus) return 1;
      const anc = focus.idx >= it.idx && focus.idx <= it.end;
      return inFocus(it) || anc ? 1 : 0.14;
    };
    const v = viewRect();
    computeCut(k);
    // While species are too close together to draw one by one, a group's species are shown as a
    // soft band instead (and only its upper branches are drawn on top).
    const crowded = (it: Item) => slotPx(it, k) / Math.max(1, it.d.leaves) < 1.6;

    // closed groups (and crowded loaded ones) first, as soft wedges, so branches draw on top
    for (const it of cut) {
      const shut = closed(it);
      if (!(shut || (it.d.stub && crowded(it))) || slotPx(it, k) < 0.25 || !wedgeVisible(it, v)) continue;
      const col = colorOf(it, c);
      ctx.beginPath();
      ctx.moveTo(it.px, it.py);
      ctx.lineTo(Math.cos(it.thMin) * R, Math.sin(it.thMin) * R);
      ctx.arc(0, 0, R, it.thMin, it.thMax);
      ctx.closePath();
      ctx.globalAlpha = alphaFor(it) * (shut ? (sel && inFocus(it) ? 0.8 : 0.55) : 0.3);
      ctx.fillStyle = col;
      ctx.fill();
      if (shut) { // a thin outline so a closed group reads as one shape
        ctx.globalAlpha = alphaFor(it) * 0.9;
        ctx.strokeStyle = col;
        ctx.lineWidth = 1 / k;
        ctx.stroke();
      }
    }

    for (const it of cut) {
      // radial edge from the parent's ring out to this node (skipped when entirely off screen,
      // and for single species while they are denser than ~1.6 pixels apart)
      const slot = it.leaf ? slotPx(it, k) : Infinity;
      if (it.parent && !(it.leaf && slot < 1.6)) {
        const ppx = Math.cos(it.theta) * it.parent.r * R;
        const ppy = Math.sin(it.theta) * it.parent.r * R;
        const out = (ppx < v.x0 && it.px < v.x0) || (ppx > v.x1 && it.px > v.x1) || (ppy < v.y0 && it.py < v.y0) || (ppy > v.y1 && it.py > v.y1);
        if (!out) {
          const lw = Math.min(baseLw, Math.max(0.8, slot * 0.75)) / k;
          ctx.strokeStyle = colorOf(it, c);
          ctx.lineWidth = sel && inFocus(it) ? lw * 1.8 : lw;
          ctx.globalAlpha = alphaFor(it);
          ctx.beginPath();
          ctx.moveTo(ppx, ppy);
          ctx.lineTo(it.px, it.py);
          ctx.stroke();
        }
      }
      // arc joining this node's children
      if (it.kids.length > 1 && !it.cc) {
        const rr = it.r * R;
        if (rr * Math.abs(it.a1 - it.a0) * k >= 0.5) {
          ctx.strokeStyle = colorOf(it, c);
          ctx.lineWidth = (sel && inFocus(it) ? baseLw * 1.8 : baseLw) / k;
          ctx.globalAlpha = alphaFor(it);
          ctx.beginPath();
          ctx.arc(0, 0, rr, it.a0, it.a1);
          ctx.stroke();
        }
      }
    }
    ctx.globalAlpha = 1;

    // Markers: a ring on the selected node, a lighter one on the branch under the pointer.
    const mark = (it: Item, radius: number, strokeWidth: number) => {
      ctx.strokeStyle = c.fg;
      ctx.fillStyle = c.bg;
      ctx.lineWidth = strokeWidth / k;
      ctx.beginPath();
      ctx.arc(it.px, it.py, radius / k, 0, TAU);
      ctx.fill();
      ctx.stroke();
    };
    if (hover && hover !== sel && hover.vis === stamp) mark(hover, 3.5, 1.2);
    if (sel && sel.vis === stamp) mark(sel, 5.5, 2);

    // Screen-space text.
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    drawGroupLabels(ctx, c, focus);
    // a selected species also names its close relatives (the others in its genus)
    drawLeafNames(ctx, c, sel && sel.leaf ? (sel.parent ?? sel) : sel);

    // A small read-out for debugging and tests (zoom, drawn nodes, loaded tiles).
    host.dataset.k = k.toFixed(1);
    host.dataset.items = String(cut.length); // nodes currently shown (the open part of the tree)
    host.dataset.collapsed = String(cut.reduce((a, i) => a + (closed(i) ? 1 : 0), 0)); // closed groups
    host.dataset.tiles = String(items.reduce((a, i) => a + (i.d.stub && i.d.kids.length ? 1 : 0), 0));
    host.dataset.labels = String(labelCount);
    host.dataset.view = view?.name ?? '';
    // On a slow machine, trade sharpness for speed: fewer canvas pixels per frame.
    const cost = performance.now() - t0;
    drawMs = drawMs ? drawMs * 0.85 + cost * 0.15 : cost;
    if (drawMs > 28 && dpr > 1 && (anim || dragging)) { dprCap = 1; resize(); }
  }

  let labelCount = 0;
  const shortName = (n: string) => (n.length > 28 ? n.slice(0, 27) + '…' : n);
  /**
   * Name the groups, but only the ones that help right now: the groups directly under the centre
   * of the tree (at first just the two domains), plus bigger closed groups once you zoom in.
   * Labels are kept inside the canvas and stacked so none overlap or get cut off.
   */
  function drawGroupLabels(ctx: CanvasRenderingContext2D, c: ReturnType<typeof themeColors>, focus: Item | null) {
    const fontPx = width < 640 ? 14 : 17;
    ctx.font = `560 ${fontPx}px ${c.display}`;
    ctx.textBaseline = 'middle';
    const k = tr.k;
    const rootItem = items[0];
    type Lab = { it: Item; px: number; side: number; sx: number; sy: number; ax: number; ay: number; ly: number; w: number };
    const cands: Lab[] = [];
    for (const it of cut) {
      if (it === rootItem) continue;
      const px = slotPx(it, k);
      const firstLevel = it.parent === rootItem && px >= 44; // wide enough to point at (slivers stay unnamed)
      const zoomedIn = k >= 2 && closed(it) && px >= LABEL_PX;
      if (!firstLevel && !zoomedIn) continue;
      const th = (it.thMin + it.thMax) / 2;
      const [sx, sy] = rimPoint(th, 22);
      if (sx < -40 || sx > width + 40 || sy < -20 || sy > h + 20) continue; // off screen
      const [ax, ay] = rimPoint(th, 8);
      cands.push({ it, px, side: Math.cos(th) >= 0 ? 1 : -1, sx, sy, ax, ay, ly: sy, w: ctx.measureText(shortName(it.d.name)).width });
    }
    cands.sort((a, b) => b.px - a.px);
    const placed = cands.slice(0, 22);
    labelCount = placed.length;
    const gap = fontPx * 1.4;
    const minY = fontPx, maxY = h - fontPx;
    // keep clear of the info window: it sits `right: max(0.75rem, 50% - 600px)` from the edge
    const panelLeft = width - Math.max(12, width / 2 - 600) - PANEL_W;
    const rightLimit = selected && wide() ? panelLeft - 14 : width - 6;
    for (const side of [1, -1]) {
      const g = placed.filter((p) => p.side === side).sort((a, b) => a.sy - b.sy);
      for (let i = 0; i < g.length; i++) g[i].ly = Math.max(g[i].ly, i ? g[i - 1].ly + gap : minY); // push down
      for (let i = g.length - 1; i >= 0; i--) g[i].ly = Math.min(g[i].ly, i < g.length - 1 ? g[i + 1].ly - gap : maxY); // keep on canvas
    }
    for (const p of placed) {
      const col = colorOf(p.it, c);
      // short coloured arc on the rim for the group's slice
      ctx.save();
      ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * (tr.x + (k * width) / 2), dpr * (tr.y + (k * h) / 2));
      ctx.strokeStyle = col; ctx.lineWidth = 3.2 / k; ctx.globalAlpha = 1;
      ctx.beginPath(); ctx.arc(0, 0, R + 6 / k, p.it.thMin, p.it.thMax); ctx.stroke(); // 6 px outside the rim at any zoom
      ctx.restore();
      // keep the whole name inside the canvas
      let x = p.sx + p.side * 14;
      if (p.side === 1) x = Math.min(x, rightLimit - p.w); else x = Math.max(x, 6 + p.w);
      if (Math.abs(p.ly - p.sy) > 2 || (p.side === 1 && x < p.sx + 10) || (p.side === -1 && x > p.sx - 10)) {
        ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.globalAlpha = 0.7;
        ctx.beginPath(); ctx.moveTo(p.ax, p.ay); ctx.lineTo(p.side === 1 ? x - 4 : x + 4, p.ly); ctx.stroke();
        ctx.globalAlpha = 1;
      }
      const dim = focus && !(p.it.idx <= focus.idx && focus.idx <= p.it.end) && !(focus.idx <= p.it.idx && p.it.idx <= focus.end);
      ctx.globalAlpha = dim ? 0.35 : 1;
      ctx.textAlign = p.side === 1 ? 'left' : 'right';
      ctx.fillStyle = c.fg;
      ctx.fillText(shortName(p.it.d.name), x, p.ly);
      ctx.globalAlpha = 1;
    }
  }

  /** Species names, once a species has room for its own name (sooner inside a selected group). */
  function drawLeafNames(ctx: CanvasRenderingContext2D, c: ReturnType<typeof themeColors>, within: Item | null) {
    const k = tr.k;
    const need = within ? 12 : 14;
    const inScope = (it: Item) => !within || (it.idx >= within.idx && it.idx <= within.end);
    // Names are only useful when you can read them: skip them if a crowd would pile up.
    let roomy = 0;
    for (const it of cut) if (it.leaf && inScope(it) && slotPx(it, k) >= need) roomy++;
    if (roomy === 0 || roomy > 60) return;
    ctx.font = `500 11px ${c.mono}`;
    ctx.textBaseline = 'middle';
    ctx.fillStyle = within ? c.fg : c.muted;
    for (const it of cut) {
      if (!it.leaf || slotPx(it, k) < need || !inScope(it)) continue;
      const [sx, sy] = rimPoint(it.theta, 7);
      if (sx < -80 || sy < -20 || sx > width + 80 || sy > h + 20) continue;
      const left = Math.cos(it.theta) < 0;
      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(left ? it.theta + Math.PI : it.theta);
      ctx.textAlign = left ? 'right' : 'left';
      const name = it.d.name.length > 30 ? it.d.name.slice(0, 29) + '…' : it.d.name;
      ctx.fillText(name, 0, 0);
      ctx.restore();
    }
  }

  const schedule = () => { if (!raf) raf = requestAnimationFrame(draw); };

  // ── Camera: smooth zoom ──────────────────────────────────────────────────
  // Two kinds of motion share one loop: a timed glide between two views (used when a taxon
  // is selected) and an eased approach to a target scale (Ctrl+scroll and the buttons).
  type View = [number, number, number]; // centre x, centre y, width — in zoom-input coordinates
  type Cam = { x: number; y: number; k: number };
  type Anim =
    | { mode: 'timed'; t0: number; dur: number; interp: (t: number) => View }
    | { mode: 'wheel'; k: number; sx: number; sy: number; ux: number; uy: number };
  let anim: Anim | null = null;
  let animRaf = 0;
  let lastTs = 0;
  let dragging = false;

  const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const clampK = (k: number) => Math.min(MAX_K, Math.max(MIN_K, k));
  const viewOf = (t: Cam): View => [(width / 2 - t.x) / t.k, (h / 2 - t.y) / t.k, width / t.k];
  const camOf = (v: View): Cam => { const k = width / v[2]; return { k, x: width / 2 - v[0] * k, y: h / 2 - v[1] * k }; };

  function applyCam(t: Cam) {
    if (zoomer) zoomer.transform(select(canvas), zoomIdentity.translate(t.x, t.y).scale(t.k));
  }
  function stopAnim() {
    anim = null;
    if (animRaf) { cancelAnimationFrame(animRaf); animRaf = 0; }
    lastTs = 0;
  }
  function kick() { if (!animRaf) animRaf = requestAnimationFrame(tick); }

  function tick(ts: number) {
    animRaf = 0;
    const a = anim;
    if (!a) return;
    const dt = Math.min(64, ts - (lastTs || ts));
    lastTs = ts;
    if (a.mode === 'timed') {
      const p = Math.min(1, (ts - a.t0) / a.dur);
      const e = p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2; // ease in-out
      applyCam(camOf(a.interp(e)));
      if (p >= 1) anim = null;
    } else {
      // Close a fraction of the remaining distance each frame (time constant ~110 ms), keeping
      // the point under the pointer fixed so the zoom feels anchored to the cursor.
      const f = 1 - Math.exp(-dt / 110);
      const lk = Math.log(tr.k);
      const lt = Math.log(a.k);
      let k = Math.exp(lk + (lt - lk) * f);
      const done = Math.abs(lt - Math.log(k)) < 0.002;
      if (done) k = a.k;
      applyCam({ k, x: a.sx - k * a.ux, y: a.sy - k * a.uy });
      if (done) anim = null;
    }
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    draw();
    if (anim) animRaf = requestAnimationFrame(tick); else lastTs = 0;
  }

  function glideTo(target: Cam) {
    if (reduceMotion()) { stopAnim(); applyCam(target); draw(); return; }
    const interp = interpolateZoom(viewOf(tr), viewOf(target)) as ((t: number) => View) & { duration: number };
    anim = { mode: 'timed', t0: performance.now(), dur: Math.min(1100, Math.max(480, interp.duration * 0.55)), interp };
    lastTs = 0;
    kick();
  }

  /** Zoom by `factor` about a screen point, easing toward the new scale. */
  function zoomAt(factor: number, sx: number, sy: number) {
    const cur = anim;
    const base = cur && cur.mode === 'wheel' ? cur.k : tr.k;
    const k = clampK(base * factor);
    let ux: number, uy: number;
    if (cur && cur.mode === 'wheel' && Math.hypot(cur.sx - sx, cur.sy - sy) < 3) {
      ux = cur.ux; uy = cur.uy;
    } else {
      ux = (sx - tr.x) / tr.k;
      uy = (sy - tr.y) / tr.k;
    }
    if (reduceMotion()) { stopAnim(); applyCam({ k, x: sx - k * ux, y: sy - k * uy }); draw(); return; }
    anim = { mode: 'wheel', k, sx, sy, ux, uy };
    kick();
  }

  function onWheel(e: WheelEvent) {
    if (!(e.ctrlKey || e.metaKey)) return; // plain scrolling keeps scrolling the page
    e.preventDefault();
    const b = canvas.getBoundingClientRect();
    const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 100 : e.deltaY;
    // Trackpad pinch sends many tiny deltas; a mouse wheel sends big steps.
    const rate = Math.abs(dy) < 40 ? 0.012 : 0.0025;
    zoomAt(Math.exp(-dy * rate), e.clientX - b.left, e.clientY - b.top);
  }

  /** Where to put the camera so a group fills the free part of the view. */
  function focusCam(it: Item): Cam {
    let x0 = it.px, y0 = it.py, x1 = it.px, y1 = it.py;
    // the group lies between its own ring and the rim, within its angular slice
    for (let i = 0; i <= 10; i++) {
      const a = it.thMin + ((it.thMax - it.thMin) * i) / 10;
      for (const rr of [R, it.r * R]) {
        const x = Math.cos(a) * rr, y = Math.sin(a) * rr;
        x0 = Math.min(x0, x); x1 = Math.max(x1, x);
        y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      }
    }
    const free = wide() ? width - PANEL_W - 60 : width - 40; // the info window covers the right
    const freeH = wide() ? h - 120 : h * 0.5 - 40;
    const fit = Math.min(free / Math.max(x1 - x0, 70), freeH / Math.max(y1 - y0, 70));
    const slot = Math.max(1e-9, R * (it.thMax - it.thMin)); // its slice of the rim at zoom 1
    // A single species: zoom until its name has about 14 px of room and is readable.
    let k = it.leaf ? 14 / slot : Math.max(1, fit);
    // Opening a group is the point of selecting it: zoom at least far enough for it to open.
    if (!it.leaf) k = Math.max(k, (1.15 * expandPx()) / slot);
    k = clampK(k);
    const sx = wide() ? (width - PANEL_W - 24) / 2 : width / 2;
    const sy = wide() ? h / 2 : h * 0.28;
    const cx = (x0 + x1) / 2;
    const cy = (y0 + y1) / 2;
    return { k, x: sx - k * (width / 2 + cx), y: sy - k * (h / 2 + cy) };
  }

  // ── Selection and the info window ────────────────────────────────────────
  const summaryCache = new Map<string, Summary>();

  const SYNTHETIC_NOTE =
    'A grouping added by this site, not an NCBI taxon. In the two-domain tree of life, eukaryotes arose from within ' +
    'the Archaea, as the sister group of the Heimdallarchaeota, the Asgard archaea closest to them. NCBI keeps ' +
    'Eukaryota as a third, separate domain.';

  async function loadSummary(it: Item) {
    if (it.d.flags & FLAG_SYNTHETIC) { summary = { status: 'ok', extract: SYNTHETIC_NOTE }; return; }
    const name = it.d.name;
    const hit = summaryCache.get(name);
    if (hit) { summary = hit; return; }
    summary = { status: 'loading' };
    let result: Summary = { status: 'none' };
    try {
      const r = await fetch(api(`/species/tree/summary?name=${encodeURIComponent(name)}`));
      if (r.ok) {
        const j = await r.json();
        if (j?.extract) result = { status: 'ok', extract: j.extract, url: j.url ?? undefined, image: j.image ?? undefined };
      }
    } catch { /* no description is fine */ }
    summaryCache.set(name, result);
    if (selected === it) summary = result;
  }

  function choose(it: Item | null) {
    selected = it;
    schedule();
    if (!it) { summary = { status: 'idle' }; return; }
    loadSummary(it);
    // If part of the tree (and so of the info window) is off screen, scroll it into view.
    const r = host.getBoundingClientRect();
    if (r.top < 0 || r.bottom > window.innerHeight) {
      host.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'center' });
    }
    // Big groups re-draw the tree around themselves. Anything smaller first re-centres on the
    // nearest group of a manageable size, then zooms within it: from the whole tree a single
    // species is a hair-thin sliver that no zoom level can make readable.
    const anchor = anchorOf(it.d);
    if (anchor && anchor !== view && itemOf.has(anchor)) {
      if (anchor === it.d) { reroot(it.d); return; }
      void rerootThenZoom(anchor, it.d);
      return;
    }
    glideTo(focusCam(it));
  }

  /** The nearest group around `rec` that is big enough to be a view of its own. */
  function anchorOf(rec: Rec): Rec | null {
    for (let a: Rec | null = rec; a; a = a.parent) if (a.leaves >= REROOT_LEAVES) return a;
    return root;
  }
  async function rerootThenZoom(anchor: Rec, target: Rec) {
    await reroot(anchor, false);
    const t = itemOf.get(target);
    if (!t) return;
    selected = t;
    loadSummary(t);
    schedule();
    glideTo(focusCam(t));
  }

  /** Re-draw the tree with `rec` at the centre, so its sub-groups get the whole circle. */
  async function reroot(rec: Rec, select = true) {
    stopAnim();
    view = rec;
    viewRec = rec;
    H = Math.max(1, rec.h);
    applyCam({ x: select && wide() ? -(PANEL_W + 24) / 2 : 0, y: 0, k: 1 });
    if (!reduceMotion()) canvas.animate([{ opacity: 0.15 }, { opacity: 1 }], { duration: 280, easing: 'ease-out' });
    // a collapsed group has nothing to draw until its tile is here
    if (rec.stub && rec.tile !== 'loaded') { if (!(await loadTile(rec))) assemble(); } else assemble();
    const top = itemOf.get(rec);
    if (select && top) { selected = top; loadSummary(top); } else { selected = null; summary = { status: 'idle' }; }
    schedule();
    scheduleTiles();
  }
  /** Go to a taxon wherever it is: select it if it is in this view, else re-centre on it. */
  function goRec(rec: Rec) {
    const it = itemOf.get(rec);
    if (it) choose(it); else reroot(rec);
  }
  function showAll() { if (root) reroot(root, false); }
  function fitAll() {
    selected = null;
    summary = { status: 'idle' };
    glideTo(homeCam());
  }

  const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
  const describe = (it: Item) => {
    const rank = capital(it.d.rank ?? 'taxon');
    return it.leaf ? rank : `${rank} with ${it.d.leaves.toLocaleString()} species`;
  };
  function lineage(it: Item): { label: string; rec?: Rec }[] {
    const out: { label: string; rec?: Rec }[] = [];
    const chain: Rec[] = [];
    for (let a = it.d.parent; a; a = a.parent) chain.unshift(a);
    for (const a of chain) {
      a.via.forEach((v) => out.push({ label: v.name }));
      out.push({ label: a.parent ? a.name : 'All life', rec: a });
    }
    it.d.via.forEach((v) => out.push({ label: v.name }));
    return out;
  }
  const trailAll = $derived.by(() => {
    const out: Rec[] = [];
    for (let a = viewRec; a; a = a.parent) out.unshift(a);
    return out;
  });
  // Long trails keep their ends: "All life › … › parent › here". The dots step up to what is hidden.
  const trail = $derived(trailAll.length > 4 ? [trailAll[0], ...trailAll.slice(-2)] : trailAll);
  const trailCut = $derived(trailAll.length > 4 ? trailAll[trailAll.length - 3] : null);
  const lineageAll = $derived(selected ? lineage(selected) : []);
  const crumbs = $derived(lineageAll.slice(-9));
  const crumbsCut = $derived(lineageAll.length > 9);
  const biggest = $derived(
    selected ? [...selected.kids].sort((a, b) => b.d.leaves - a.d.leaves).slice(0, 6) : []
  );

  // ── Search ───────────────────────────────────────────────────────────────
  let searchTimer = 0;
  function onSearchInput() {
    window.clearTimeout(searchTimer);
    const q = query.trim();
    if (q.length < 3 || !usingPack) { hits = []; searching = false; return; }
    searching = true;
    searchTimer = window.setTimeout(async () => {
      try {
        const r = await fetch(api(`/tree/search?q=${encodeURIComponent(q)}`));
        hits = r.ok ? ((await r.json()).results as Hit[]) : [];
      } catch { hits = []; }
      searching = false;
    }, 200);
  }

  /** Jump to a search result: make sure the group holding it is loaded, then select it. */
  async function goTo(hit: Hit) {
    hits = [];
    query = hit.name;
    let rec = byTaxid.get(hit.target);
    if (!rec && hit.tile) {
      const stub = byTaxid.get(hit.tile);
      if (stub) await loadTile(stub);
      rec = byTaxid.get(hit.target);
    }
    if (!rec) return;
    if (!itemOf.get(rec) && root) { await reroot(root, false); rec = byTaxid.get(hit.target); }
    const it = rec ? itemOf.get(rec) : undefined;
    if (it) choose(it);
  }

  // ── Pointer ──────────────────────────────────────────────────────────────
  /**
   * What is under the pointer? A node, or any part of a branch: a radial line counts as the
   * taxon it leads to, the arc that joins a group's children counts as that group, and a
   * collapsed wedge counts as its group. The nearest one wins, with a small preference for a node.
   */
  function pick(ev: PointerEvent | MouseEvent): Item | null {
    if (!cut.length) return null;
    const b = canvas.getBoundingClientRect();
    const wx = (ev.clientX - b.left - tr.x) / tr.k - width / 2;
    const wy = (ev.clientY - b.top - tr.y) / tr.k - h / 2;
    const slop = 9 / tr.k;

    const rho = Math.hypot(wx, wy);
    let phi = Math.atan2(wy, wx);
    while (phi < THETA0) phi += TAU;
    while (phi >= THETA0 + TAU) phi -= TAU;

    let best: Item | null = null;
    let bestD = Infinity;
    let nodeBest: Item | null = null;
    let nodeD = Infinity;
    for (const it of cut) {
      const dn = Math.hypot(it.px - wx, it.py - wy);
      if (dn < nodeD) { nodeD = dn; nodeBest = it; }
      if (closed(it) && rho >= it.r * R && rho <= R && phi >= it.thMin && phi <= it.thMax) {
        return it; // inside a collapsed wedge
      }
      if (it.parent) {
        // radial line from the parent's ring out to this node
        const r0 = it.parent.r * R;
        const r1 = it.r * R;
        const da = Math.abs(phi - it.theta);
        const ang = Math.min(da, TAU - da);
        const d = rho >= r0 && rho <= r1
          ? 2 * rho * Math.sin(Math.min(ang, Math.PI) / 2)
          : Math.hypot(wx - Math.cos(it.theta) * (rho < r0 ? r0 : r1), wy - Math.sin(it.theta) * (rho < r0 ? r0 : r1));
        if (d < bestD) { bestD = d; best = it; }
      }
      if (it.kids.length > 1 && !it.cc) {
        // arc joining this node's children
        const rr = it.r * R;
        const d = phi >= it.a0 && phi <= it.a1
          ? Math.abs(rho - rr)
          : Math.min(
              Math.hypot(wx - Math.cos(it.a0) * rr, wy - Math.sin(it.a0) * rr),
              Math.hypot(wx - Math.cos(it.a1) * rr, wy - Math.sin(it.a1) * rr)
            );
        if (d < bestD) { bestD = d; best = it; }
      }
    }
    if (nodeBest && nodeD <= slop && nodeD <= bestD + 3 / tr.k) return nodeBest;
    return bestD <= slop ? best : null;
  }
  function onMove(ev: PointerEvent) {
    const it = pick(ev);
    if (it !== hover) { hover = it; schedule(); }
    const b = host.getBoundingClientRect();
    tip = { x: ev.clientX - b.left, y: ev.clientY - b.top };
    canvas.style.cursor = it ? 'pointer' : 'grab';
  }
  function onLeave() { if (hover) { hover = null; schedule(); } }
  function onClick(ev: MouseEvent) {
    const it = pick(ev);
    if (it) choose(it === selected ? null : it);
    else if (selected) choose(null);
  }
  const zoomBy = (f: number) => zoomAt(f, width / 2, h / 2);

  function resize() {
    const b = host.getBoundingClientRect();
    width = b.width; h = height;
    dpr = Math.min(window.devicePixelRatio || 1, dprCap);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(h * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${h}px`;
    assemble();
    schedule();
    scheduleTiles();
  }

  // ── Start-up ─────────────────────────────────────────────────────────────
  async function loadTree(): Promise<Rec | null> {
    // Preferred: the pre-built pack (skeleton now, tiles on demand).
    try {
      const m = await fetch(api('/tree/pack/manifest'));
      if (m.ok) {
        const man = await m.json();
        ranks = man.ranks; version = man.version; N = man.total_leaves; H = Math.max(1, man.height);
        const r = await fetch(api(`/tree/pack/${version}/skeleton`));
        if (!r.ok) throw new Error(`skeleton ${r.status}`);
        const recs = ingest((await r.json()) as Cols, null);
        usingPack = true;
        return recs[0] ?? null;
      }
    } catch (e) {
      console.warn('tree pack unavailable, using the database tree', e);
    }
    // Fallback: a small tree straight from the database.
    usingPack = false;
    const nodes = await source.getNodes({ minX: -Infinity, maxX: Infinity, minY: -Infinity, maxY: Infinity, zoom: 0 });
    const r = fromNodes(nodes);
    if (r) { N = Math.max(1, r.leaves); H = Math.max(1, r.h); }
    return r;
  }

  onMount(() => {
    const ro = new ResizeObserver(() => { if (status === 'ready') resize(); });
    const mo = new MutationObserver(schedule);
    // The theme attributes live on the app wrapper (+layout.svelte), not on <html>.
    const themed = host.closest('[data-theme]') ?? document.documentElement;
    mo.observe(themed, { attributes: true, attributeFilter: ['data-theme', 'data-appearance'] });
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (selected) choose(null);
      else if (view?.parent) reroot(view.parent, false);
    };
    window.addEventListener('keydown', onKey);
    canvas.addEventListener('wheel', onWheel, { passive: false });

    (async () => {
      try {
        const r = await loadTree();
        if (!r) { status = 'empty'; return; }
        root = r;
        view = r;
        viewRec = r;
        groups = pickClades(root);
        nLeaves = N;
        status = 'ready';
        await Promise.resolve();
        zoomer = zoom<HTMLCanvasElement, unknown>()
          .scaleExtent([MIN_K, MAX_K])
          // Wheel zoom is handled above (eased); d3 only does drag panning and touch pinch.
          .filter((e: Event) => e.type !== 'wheel' && !(e as MouseEvent).button)
          .on('start', (e) => { if (e.sourceEvent) dragging = true; })
          .on('end', () => { dragging = false; scheduleTiles(); })
          .on('zoom', (e) => {
            tr = e.transform;
            if (e.sourceEvent) stopAnim(); // the user took over the camera
            schedule();
            scheduleTiles();
          });
        select(canvas).call(zoomer).on('dblclick.zoom', null);
        resize();
        ro.observe(host);
      } catch (e) {
        errorText = e instanceof Error ? e.message : String(e);
        status = 'error';
      }
    })();

    return () => {
      ro.disconnect(); mo.disconnect();
      window.removeEventListener('keydown', onKey);
      canvas.removeEventListener('wheel', onWheel);
      window.clearTimeout(tileTimer);
      window.clearTimeout(searchTimer);
      stopAnim();
      if (raf) cancelAnimationFrame(raf);
    };
  });
</script>

<div
  class="radial"
  bind:this={host}
  style:height="{height}px"
  role="group"
  aria-label="Radial tree of life with {nLeaves} species; the main clades are named around the outer ring."
>
  <canvas
    bind:this={canvas}
    onpointermove={onMove}
    onpointerleave={onLeave}
    onclick={onClick}
  ></canvas>

  {#if status === 'loading'}
    <p class="note">Loading the tree…</p>
  {:else if status === 'error'}
    <p class="note err">Could not load the tree ({errorText}).</p>
  {:else if status === 'empty'}
    <p class="note">No species in the database yet. Fetch a taxon from the Database page to grow the tree.</p>
  {:else}
    <div class="controls">
      <button type="button" class="ctl" onclick={() => zoomBy(1.7)} aria-label="Zoom in">+</button>
      <button type="button" class="ctl" onclick={() => zoomBy(1 / 1.7)} aria-label="Zoom out">−</button>
      <button type="button" class="ctl wide" onclick={fitAll}>Fit</button>
    </div>
    {#if viewRec && viewRec !== root}
      <nav class="trail" aria-label="Where you are in the tree">
        {#each trail as t, i (t.taxid)}
          {#if i > 0}<span class="tsep" aria-hidden="true">›</span>{/if}
          {#if i === 1 && trailCut}
            <button type="button" class="tbtn" title="Show the levels in between" onclick={() => trailCut && reroot(trailCut)}>…</button>
            <span class="tsep" aria-hidden="true">›</span>
          {/if}
          {#if i < trail.length - 1}
            <button type="button" class="tbtn" onclick={() => reroot(t)}>{t.parent ? t.name : 'All life'}</button>
          {:else}
            <span class="here">{t.parent ? t.name : 'All life'}</span>
          {/if}
        {/each}
      </nav>
    {/if}
    {#if usingPack}
      <div class="search">
        <input
          type="search"
          placeholder="Find a species or group"
          aria-label="Find a species or group"
          autocomplete="off"
          bind:value={query}
          oninput={onSearchInput}
          onkeydown={(e) => { if (e.key === 'Enter' && hits[0]) goTo(hits[0]); }}
        />
        {#if hits.length}
          <ul class="hits">
            {#each hits as hit (hit.taxid)}
              <li>
                <button type="button" onclick={() => goTo(hit)}>
                  <span class="hn">{hit.name}</span>
                  <span class="hm">{capital(hit.rank)}{hit.n > 1 ? `, ${hit.n.toLocaleString()} species` : ''}</span>
                </button>
              </li>
            {/each}
          </ul>
        {:else if searching}
          <p class="hits-note">Searching…</p>
        {/if}
      </div>
    {/if}
    {#if busyTiles > 0}<p class="busy" aria-live="polite">Loading detail…</p>{/if}
    {#if !selected}
      <p class="hint">Click a group to bring it to the centre. Ctrl + scroll to zoom, drag to move.</p>
    {/if}
  {/if}

  {#if hover && hover !== selected}
    <div class="tip" style:left="{tip.x + 14}px" style:top="{tip.y + 14}px">
      <div class="tip-name">{hover.d.name}</div>
      <div class="tip-meta">{describe(hover)}</div>
    </div>
  {/if}

  {#if selected}
    <aside class="panel" aria-label="About {selected.d.name}">
      <div class="panel-body">
        <button type="button" class="x" aria-label="Close" onclick={() => choose(null)}>×</button>

        {#if summary.status === 'ok' && summary.image && !imageFailed.has(summary.image)}
          <figure class="p-photo">
            <img
              src={summary.image}
              alt="{selected.d.name}, from Wikipedia"
              loading="lazy"
              referrerpolicy="no-referrer"
              onerror={() => summary.status === 'ok' && summary.image && (imageFailed = new Set(imageFailed).add(summary.image))}
            />
          </figure>
        {/if}

        <h3 class="p-name">{selected.d.name}</h3>
        <p class="p-sub">{describe(selected)}</p>

        {#if summary.status === 'loading'}
          <p class="p-text dim">Loading description…</p>
        {:else if summary.status === 'ok'}
          <p class="p-text">{summary.extract}</p>
          {#if summary.url}<p class="p-src">From <a href={summary.url} target="_blank" rel="noopener noreferrer">Wikipedia</a></p>{/if}
        {:else if summary.status === 'none'}
          <p class="p-text dim">No description found for this name.</p>
        {/if}

        {#if crumbs.length}
          <div class="p-block">
            <div class="p-label">Lineage</div>
            <p class="p-crumbs">
              {#if crumbsCut}<span class="sep">…</span>{/if}
              {#each crumbs as c, i}
                {#if i > 0 || crumbsCut}<span class="sep">›</span>{/if}
                {#if c.rec}
                  <button type="button" class="crumb" onclick={() => c.rec && goRec(c.rec)}>{c.label}</button>
                {:else}
                  <span>{c.label}</span>
                {/if}
              {/each}
            </p>
          </div>
        {/if}

        {#if biggest.length}
          <div class="p-block">
            <div class="p-label">Largest groups inside</div>
            <ul class="p-kids">
              {#each biggest as k (k.idx)}
                <li>
                  <button type="button" class="kid" onclick={() => choose(k)}>
                    <span>{k.d.name}</span><span class="n">{k.d.leaves.toLocaleString()}</span>
                  </button>
                </li>
              {/each}
            </ul>
          </div>
        {/if}

        {#if selected.collapsed}
          <p class="p-text dim">Zoom in on this group to see the branches inside it.</p>
        {/if}

        <div class="p-actions">
          {#if (selected.d.flags & FLAG_PAGE) === FLAG_PAGE}
            <button type="button" class="primary" onclick={() => selected && onSelect({ taxid: selected.d.taxid, name: selected.d.name })}>
              Open page
            </button>
          {/if}
          <button type="button" onclick={showAll}>Back to all life</button>
        </div>
      </div>
    </aside>
  {/if}
</div>

<style>
  .radial { position: relative; width: 100%; overflow: hidden; touch-action: pan-y; }
  canvas { display: block; cursor: grab; }
  .note { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; color: var(--fg-muted); }
  .note.err { color: #e5484d; }
  .controls { position: absolute; top: 0.5rem; left: max(0.75rem, calc(50% - 560px)); display: grid; gap: 4px; }
  .ctl {
    width: 2.2rem; padding: 0.35rem 0; font-size: 1rem; letter-spacing: 0; text-transform: none;
    background: var(--bg-raised); border-color: var(--border-strong);
  }
  .ctl.wide { font-size: 0.8rem; }
  .hint { position: absolute; left: max(0.75rem, calc(50% - 560px)); bottom: 0.5rem; max-width: 13rem; margin: 0; font-size: 0.85rem; color: var(--fg-dim); pointer-events: none; }
  .search { position: absolute; top: 0.5rem; left: calc(max(0.75rem, calc(50% - 560px)) + 2.9rem); width: min(13.5rem, calc(100% - 4.5rem)); z-index: 7; }
  .search input {
    width: 100%; padding: 0.5rem 0.75rem; border: 1px solid var(--border-strong); border-radius: 6px;
    background: var(--bg-raised); color: var(--fg); font: inherit; font-size: 0.95rem;
  }
  .search input:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
  .trail {
    position: absolute; top: 3.2rem; left: calc(max(0.75rem, calc(50% - 560px)) + 2.9rem); z-index: 6;
    display: flex; flex-wrap: nowrap; align-items: center; gap: 0.15rem 0.35rem; max-width: calc(100% - 22rem); overflow: hidden; white-space: nowrap;
    font-size: 0.95rem; color: var(--fg-muted);
  }
  .tbtn {
    padding: 0.1rem 0.45rem; border: 1px solid var(--border-strong); border-radius: 999px; background: var(--bg-raised);
    color: var(--fg); letter-spacing: 0; text-transform: none; font-family: var(--font-body); font-size: 0.9rem; font-weight: 500;
  }
  .tbtn:hover { border-color: var(--accent); color: var(--accent); background: var(--accent-dim); }
  .tsep { color: var(--fg-dim); }
  .here { font-weight: 600; color: var(--fg); padding: 0.1rem 0.2rem; }
  .hits {
    list-style: none; margin: 4px 0 0; padding: 4px; border: 1px solid var(--border-strong); border-radius: 6px;
    background: var(--bg-raised); box-shadow: 0 10px 28px rgba(0, 0, 0, 0.3);
  }
  .hits button {
    display: grid; width: 100%; gap: 0; padding: 0.4rem 0.55rem; border: 0; border-radius: 4px; background: transparent;
    color: var(--fg); letter-spacing: 0; text-transform: none; font-family: var(--font-body); text-align: left;
  }
  .hits button:hover { background: var(--accent-dim); color: var(--fg); }
  .hn { font-weight: 560; font-size: 0.98rem; }
  .hm { color: var(--fg-muted); font-size: 0.85rem; }
  .hits-note { margin: 4px 0 0; padding: 0.35rem 0.6rem; color: var(--fg-muted); font-size: 0.9rem; }
  .busy { position: absolute; top: 3rem; right: max(0.9rem, calc(50% - 590px)); margin: 0; font-size: 0.85rem; color: var(--fg-dim); pointer-events: none; }
  .tip {
    position: absolute; z-index: 5; max-width: 18rem; pointer-events: none;
    padding: 0.5rem 0.7rem; border: 1px solid var(--border-strong); border-radius: 6px;
    background: var(--bg-raised); color: var(--fg); box-shadow: 0 6px 20px rgba(0, 0, 0, 0.25);
  }
  .tip-name { font-family: var(--font-display); font-weight: 560; font-size: 1rem; }
  .tip-meta { font-size: 0.85rem; color: var(--fg-muted); }

  .panel {
    position: absolute; z-index: 6; top: 0.75rem; right: max(0.75rem, calc(50% - 600px));
    width: 460px; max-width: calc(100% - 1.5rem); max-height: calc(100% - 1.5rem);
    display: flex; flex-direction: column; overflow: hidden;
    border: 1px solid var(--border-strong); border-radius: 8px;
    background: var(--bg-raised); color: var(--fg); box-shadow: 0 12px 34px rgba(0, 0, 0, 0.32);
    animation: panel-in 0.18s var(--ease-out);
  }
  .panel-body { position: relative; flex: 1; min-height: 0; overflow-y: auto; padding: 1.1rem 1.3rem 1.3rem; }
  @keyframes panel-in { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
  @media (prefers-reduced-motion: reduce) { .panel { animation: none; } }
  .x {
    position: absolute; top: 0.5rem; right: 0.5rem; z-index: 1; width: 1.9rem; height: 1.9rem; padding: 0;
    font-size: 1.2rem; line-height: 1; letter-spacing: 0; text-transform: none;
    border-radius: 999px; border-color: var(--border-strong);
    background: color-mix(in srgb, var(--bg-inset) 88%, transparent); color: var(--fg);
  }
  .p-photo { margin: 0 0 0.9rem; border-radius: 6px; overflow: hidden; background: var(--bg-inset); }
  .p-photo img { display: block; width: 100%; max-height: 210px; object-fit: cover; object-position: center 30%; }

  /* Botanical theme: the window becomes a small wooden board with a recessed leaf panel. */
  :global(.app-root[data-theme='botanical']) .panel {
    padding: 12px; border: 0; border-radius: 16px; background: var(--wood);
    box-shadow:
      0 20px 44px rgba(0, 0, 0, 0.42),
      inset 0 1px 0 rgba(255, 255, 255, 0.38),
      inset 0 -2px 0 rgba(0, 0, 0, 0.32),
      inset 0 0 0 1px rgba(45, 25, 8, 0.6);
  }
  :global(.app-root[data-theme='botanical']) .panel-body {
    border-radius: 9px; background-color: var(--bg-inset);
    background-image: var(--vein-corner); background-repeat: no-repeat;
    background-position: right -48px bottom -52px; background-size: 250px;
    box-shadow: inset 0 3px 10px rgba(0, 0, 0, 0.3), 0 0 0 1px rgba(45, 25, 8, 0.55);
  }
  :global(.app-root[data-theme='botanical']) .p-photo {
    padding: 5px; border-radius: 7px; background: var(--wood);
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3), inset 0 0 0 1px rgba(45, 25, 8, 0.5);
  }
  :global(.app-root[data-theme='botanical']) .p-photo img { border-radius: 3px; }
  :global(.app-root[data-theme='botanical']) .p-name::after {
    content: ''; display: block; height: 16px; margin-top: 0.3rem;
    background: var(--vine-line) left center / 160px 16px repeat-x;
  }
  .p-name { font-size: 1.55rem; line-height: 1.15; padding-right: 2rem; }
  .p-sub { margin: 0.25rem 0 0.8rem; color: var(--fg-muted); font-size: 0.95rem; }
  .p-text { margin: 0 0 0.35rem; font-size: 0.95rem; line-height: 1.55; }
  .p-text.dim { color: var(--fg-dim); }
  .p-src { margin: 0 0 0.9rem; font-size: 0.85rem; color: var(--fg-dim); }
  .p-block { margin-top: 0.9rem; }
  .p-label { font-size: 0.85rem; font-weight: 600; color: var(--fg-muted); margin-bottom: 0.3rem; }
  .p-crumbs { margin: 0; font-size: 0.9rem; line-height: 1.7; color: var(--fg-muted); }
  .sep { margin: 0 0.3rem; color: var(--fg-dim); }
  .crumb {
    padding: 0; border: 0; background: none; color: var(--accent); letter-spacing: 0; text-transform: none;
    font: inherit; cursor: pointer; text-decoration: underline; text-underline-offset: 2px;
  }
  .p-kids { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
  .kid {
    display: flex; width: 100%; justify-content: space-between; gap: 1rem; padding: 0.35rem 0.5rem;
    border: 0; border-radius: 4px; background: transparent; color: var(--fg); letter-spacing: 0;
    text-transform: none; font-family: var(--font-body); font-size: 0.95rem; font-weight: 500; text-align: left;
  }
  .kid:hover { background: var(--accent-dim); color: var(--fg); }
  .kid .n { color: var(--fg-dim); font-variant-numeric: tabular-nums; }
  .p-actions { display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 1.1rem; }
  .p-actions button { padding: 0.6em 1em; }

  @media (max-width: 899px) {
    .panel { top: auto; bottom: 0.75rem; left: 0.75rem; right: 0.75rem; width: auto; max-height: 58%; }
  }
</style>
