// MemSearch — десктоп-экраны в Figma (MEM-32/33/40/50).
// Собирается в code.js скриптом build.py (добавляет IMAGES — обложки в base64).
// Создаёт страницу «Desktop — MemSearch»: стили цветов и текста, компоненты
// (кнопки, чипы, карточка видео, сайдбар с вариантами) и 9 экранов 1440 px на auto-layout.

/* global figma, IMAGES */

let FAMILY = 'Golos Text';

const C = {
  bg: '#E9EAFC', surface: '#FCFCFE', primary: '#5A4DFF', soft: '#ECEBFF', soft2: '#F3F2FF',
  lilac: '#DEDDFD', text: '#1C1C24', muted: '#5E5E70', body: '#3A3A48', ink: '#3F33D6',
  pinkBg: '#FFECFE', pink: '#9A1E94', blueBg: '#E3EEFF', blue: '#1F56C4', grayBg: '#ECECF1',
  white: '#FFFFFF', dark: '#1C1C24', accentPink: '#E85EE3', accentBlue: '#3B82F6', violet: '#8F87F7',
  navy: '#2563D1', plum: '#B829B2'
};

const STYLE = {}; // имя цвета -> id стиля заливки

function rgb(h) {
  const s = h.replace('#', '');
  return { r: parseInt(s.slice(0, 2), 16) / 255, g: parseInt(s.slice(2, 4), 16) / 255, b: parseInt(s.slice(4, 6), 16) / 255 };
}

function paint(color, opacity) {
  return [{ type: 'SOLID', color: rgb(color), opacity: opacity === undefined ? 1 : opacity }];
}

function setFill(node, color, opacity) {
  const name = Object.keys(C).find((k) => C[k] === color);
  if (name && STYLE[name] && (opacity === undefined || opacity === 1)) {
    node.fillStyleId = STYLE[name];
  } else {
    node.fills = paint(color, opacity);
  }
}

// ---------- примитивы ----------

const pending = new Map(); // id -> {h, v} — размеры, которые ставятся после вставки в родителя

function pads(p) {
  if (p === undefined) return [0, 0, 0, 0];
  if (typeof p === 'number') return [p, p, p, p];
  if (p.length === 2) return [p[0], p[1], p[0], p[1]];
  return p;
}

// Фрейм с auto-layout. o: dir (VERTICAL|HORIZONTAL|NONE), gap, pad, fill, radius, w, h,
// fillW/fillH (растянуть в родителе), align, justify, wrap, rowGap, stroke, shadow, clip.
function box(name, o, kids) {
  o = o || {};
  const f = figma.createFrame();
  f.name = name;
  f.fills = [];
  if (o.fill) setFill(f, o.fill, o.opacity);
  f.clipsContent = !!o.clip;
  f.resize(o.w || 10, o.h || 10);
  if (o.dir !== 'NONE') {
    f.layoutMode = o.dir || 'VERTICAL';
    f.itemSpacing = o.gap || 0;
    const [t, r, b, l] = pads(o.pad);
    f.paddingTop = t; f.paddingRight = r; f.paddingBottom = b; f.paddingLeft = l;
    f.primaryAxisAlignItems = o.justify || 'MIN';
    f.counterAxisAlignItems = o.align || 'MIN';
    if (o.wrap) { f.layoutWrap = 'WRAP'; f.counterAxisSpacing = o.rowGap === undefined ? (o.gap || 0) : o.rowGap; }
    f.layoutSizingHorizontal = o.w ? 'FIXED' : 'HUG';
    f.layoutSizingVertical = o.h ? 'FIXED' : 'HUG';
  }
  if (o.radius) f.cornerRadius = o.radius;
  if (o.stroke) {
    f.strokes = paint(o.stroke, o.strokeOpacity === undefined ? 1 : o.strokeOpacity);
    f.strokeWeight = o.strokeWeight || 1;
    f.strokeAlign = 'INSIDE';
    if (o.dashed) f.dashPattern = [6, 5];
  }
  if (o.shadow) {
    f.effects = [{ type: 'DROP_SHADOW', color: Object.assign(rgb('#241F5C'), { a: 0.06 }), offset: { x: 0, y: 8 }, radius: 24, spread: 0, visible: true, blendMode: 'NORMAL' }];
  }
  if (o.fillW || o.fillH) pending.set(f.id, { h: o.fillW ? 'FILL' : null, v: o.fillH ? 'FILL' : null });
  (kids || []).forEach((k) => add(f, k));
  return f;
}

function add(parent, child) {
  if (!child) return;
  parent.appendChild(child);
  const p = pending.get(child.id);
  if (p && parent.layoutMode && parent.layoutMode !== 'NONE') {
    if (p.h) child.layoutSizingHorizontal = 'FILL';
    if (p.v) child.layoutSizingVertical = 'FILL';
  }
}

// Текст. o: size, weight (Regular|Medium|SemiBold), color, lh, w (фикс. ширина), fillW,
// align, lines (обрезать до N строк), ls (% межбуквенного).
function txt(s, o) {
  o = o || {};
  const t = figma.createText();
  t.fontName = { family: FAMILY, style: weight(o.weight || 'Regular') };
  t.characters = s;
  t.fontSize = o.size || 14;
  setFill(t, o.color || C.text);
  t.lineHeight = { value: o.lh || Math.round((o.size || 14) * 1.4), unit: 'PIXELS' };
  t.letterSpacing = { value: o.ls === undefined ? -2 : o.ls, unit: 'PERCENT' };
  if (o.align) t.textAlignHorizontal = o.align;
  if (o.w) { t.textAutoResize = 'HEIGHT'; t.resize(o.w, t.height); }
  if (o.lines) { t.textTruncation = 'ENDING'; t.maxLines = o.lines; }
  if (o.fillW) { t.textAutoResize = 'HEIGHT'; pending.set(t.id, { h: 'FILL', v: null }); }
  if (o.style && TSTYLE[o.style]) t.textStyleId = TSTYLE[o.style];
  return t;
}

const TSTYLE = {};

function weight(w) {
  return FAMILY === 'Inter' && w === 'SemiBold' ? 'Semi Bold' : w;
}

function svgIcon(name, path, size, color, filled) {
  const stroke = filled ? 'none' : color;
  const fill = filled ? color : 'none';
  const n = figma.createNodeFromSvg(
    `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="${fill}" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${path}</svg>`
  );
  n.name = 'Icon/' + name;
  n.resize(size, size);
  return n;
}

const ICON = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  chevron: '<path d="m6 9 6 6 6-6"/>',
  arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  back: '<path d="M19 12H5M11 18l-6-6 6-6"/>',
  home: '<path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>',
  spaces: '<circle cx="12" cy="8.5" r="4.5"/><circle cx="8" cy="15" r="4.5"/><circle cx="16" cy="15" r="4.5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6"/>',
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 0 1 1-1h10"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/>',
  play: '<path d="M7 4.5v15l13-7.5z"/>',
  telegram: '<path d="M21.5 4.2 2.9 11.4c-1.3.5-1.3 1.2-.2 1.6l4.8 1.5 1.8 5.6c.2.6.4.8.9.8.4 0 .6-.2.9-.5l2.3-2.2 4.7 3.5c.9.5 1.5.2 1.7-.8l3.1-14.6c.3-1.3-.5-1.8-1.4-1.5z"/>'
};

const imageHash = {};
function imageFill(key) {
  if (!imageHash[key]) imageHash[key] = figma.createImage(figma.base64Decode(IMAGES[key])).hash;
  return [{ type: 'IMAGE', imageHash: imageHash[key], scaleMode: 'FILL' }];
}

// Обложка 9:16 с подписями поверх (рамка без auto-layout).
function thumb(key, w, h, radius, badges) {
  const f = figma.createFrame();
  f.name = 'Thumb';
  f.resize(w, h);
  f.cornerRadius = radius;
  f.clipsContent = true;
  f.fills = key ? imageFill(key) : paint(C.lilac);
  (badges || []).forEach((b) => {
    const chip = pill(b.text, { fill: C.dark, opacity: 0.72, color: C.white, size: 11, h: 22, padX: 8 });
    f.appendChild(chip);
    chip.x = b.right ? w - chip.width - 10 : 10;
    chip.y = b.bottom ? h - chip.height - 10 : 10;
  });
  return f;
}

function pill(label, o) {
  o = o || {};
  const kids = [];
  if (o.iconLeft) kids.push(svgIcon(o.iconLeft, ICON[o.iconLeft], o.iconSize || 14, o.color || C.text, o.iconFilled));
  kids.push(txt(label, { size: o.size || 13, weight: o.weight || 'Medium', color: o.color || C.text, lh: Math.round((o.size || 13) * 1.35) }));
  if (o.iconRight) kids.push(svgIcon(o.iconRight, ICON[o.iconRight], o.iconSize || 14, o.iconColor || o.color || C.text));
  return box(o.name || 'Pill', {
    dir: 'HORIZONTAL', gap: 6, align: 'CENTER', justify: 'CENTER', h: o.h || 36, w: o.w,
    pad: [0, o.padX || 14], radius: 60, fill: o.fill, opacity: o.opacity,
    stroke: o.stroke, strokeOpacity: o.strokeOpacity, fillW: o.fillW
  }, kids);
}

// ---------- стили ----------

async function makeStyles() {
  const existing = await figma.getLocalPaintStylesAsync();
  Object.keys(C).forEach((k) => {
    const name = 'MemSearch/' + k;
    let s = existing.find((x) => x.name === name);
    if (!s) { s = figma.createPaintStyle(); s.name = name; }
    s.paints = paint(C[k]);
    STYLE[k] = s.id;
  });
  const texts = await figma.getLocalTextStylesAsync();
  const defs = {
    'Display 32': [32, 'Medium', 42, -4], 'Title 28': [28, 'Medium', 39, -4], 'Title 26': [26, 'Medium', 36, -4],
    'Heading 22': [22, 'Medium', 31, -4], 'Heading 18': [18, 'Medium', 25, -4], 'Body 16': [16, 'Regular', 22, -2],
    'Body 15 Medium': [15, 'Medium', 21, -2], 'Body 14': [14, 'Regular', 20, -2], 'Body 14 Medium': [14, 'Medium', 20, -2],
    'Caption 13': [13, 'Regular', 18, -2], 'Caption 12': [12, 'Regular', 17, -2], 'Label 11': [11, 'Medium', 15, -2]
  };
  Object.keys(defs).forEach((k) => {
    const [size, wt, lh, ls] = defs[k];
    const name = 'MemSearch/' + k;
    let s = texts.find((x) => x.name === name);
    if (!s) { s = figma.createTextStyle(); s.name = name; }
    s.fontName = { family: FAMILY, style: weight(wt) };
    s.fontSize = size;
    s.lineHeight = { value: lh, unit: 'PIXELS' };
    s.letterSpacing = { value: ls, unit: 'PERCENT' };
    TSTYLE[k] = s.id;
  });
}

// ---------- компоненты ----------

const COMP = {};

function component(node, name) {
  const c = figma.createComponentFromNode(node);
  c.name = name;
  return c;
}

function buildComponents(page) {
  const board = box('Components', { dir: 'VERTICAL', gap: 40, pad: 48, fill: C.bg, radius: 24 });
  page.appendChild(board);
  board.appendChild(txt('Components', { style: 'Title 28', size: 28, weight: 'Medium', ls: -4 }));

  const row = (title, nodes) => {
    const r = box(title, { dir: 'VERTICAL', gap: 16 }, [txt(title, { size: 13, color: C.muted, weight: 'Medium' })]);
    const line = box('Row', { dir: 'HORIZONTAL', gap: 24, align: 'MIN' });
    nodes.forEach((n) => line.appendChild(n));
    r.appendChild(line);
    board.appendChild(r);
  };

  // Кнопки
  const bp = pill('Button', { name: 'Button', fill: C.primary, color: C.white, size: 16, h: 52, padX: 28 });
  const bs = pill('Button', { name: 'Button', fill: C.soft, color: C.ink, size: 16, h: 52, padX: 28 });
  const bo = pill('Button', { name: 'Button', fill: C.surface, color: C.text, size: 14, h: 40, padX: 16, stroke: C.primary, strokeOpacity: 0.2 });
  COMP.btnPrimary = component(bp, 'Button/Primary');
  COMP.btnSecondary = component(bs, 'Button/Secondary');
  COMP.btnOutline = component(bo, 'Button/Outline');
  row('Buttons', [COMP.btnPrimary, COMP.btnSecondary, COMP.btnOutline]);

  // Чипы фильтра
  const cOn = pill('Food', { name: 'Chip', fill: C.primary, color: C.white, iconRight: 'close', iconColor: C.white, iconSize: 12 });
  const cOff = pill('Food', { name: 'Chip', fill: C.surface, color: C.text, stroke: C.primary, strokeOpacity: 0.2 });
  COMP.chipOn = component(cOn, 'Chip/Selected');
  COMP.chipOff = component(cOff, 'Chip/Default');
  const tags = [['Tag/Violet', C.soft, C.ink], ['Tag/Pink', C.pinkBg, C.pink], ['Tag/Blue', C.blueBg, C.blue], ['Tag/Gray', C.grayBg, C.body]]
    .map(([n, bg, fg]) => { const c = component(pill('Space', { name: 'Tag', fill: bg, color: fg, size: 12, h: 22, padX: 9 }), n); COMP[n] = c; return c; });
  row('Chips & tags', [COMP.chipOn, COMP.chipOff].concat(tags));

  // Карточка видео
  const card = box('Video card', { dir: 'VERTICAL', gap: 10, w: 174 }, [
    thumb('clip-11', 174, 309, 18, [{ text: 'TikTok' }, { text: '0:25', right: true, bottom: true }]),
    txt('Video title in two lines at most, the rest is cut', { size: 14, weight: 'Medium', lh: 20, w: 174, lines: 2 }),
    COMP['Tag/Pink'].createInstance()
  ]);
  card.children[1].name = 'Title';
  card.children[2].name = 'Space tag';
  COMP.card = component(card, 'Video card');
  row('Video card', [COMP.card]);

  // Сайдбар: варианты Active = Home / Spaces / Profile
  const sides = ['Home', 'Spaces', 'Profile'].map((a) => {
    const c = component(sidebar(a), 'Active=' + a);
    return c;
  });
  const set = figma.combineAsVariants(sides, board);
  set.name = 'Sidebar';
  set.layoutMode = 'HORIZONTAL';
  set.itemSpacing = 24;
  set.paddingTop = set.paddingBottom = set.paddingLeft = set.paddingRight = 24;
  set.layoutSizingHorizontal = 'HUG';
  set.layoutSizingVertical = 'HUG';
  COMP.sidebar = {};
  sides.forEach((c) => { COMP.sidebar[c.name.split('=')[1]] = c; });
  return board;
}

function sidebar(active) {
  const nav = box('Nav', { dir: 'VERTICAL', gap: 4, fillW: true }, [['Home', 'home'], ['Spaces', 'spaces'], ['Profile', 'user']].map(([label, ic]) => {
    const on = label === active;
    return box('Nav/' + label, { dir: 'HORIZONTAL', gap: 12, align: 'CENTER', h: 44, pad: [0, 12], radius: 14, fill: on ? C.soft : undefined, fillW: true }, [
      svgIcon(ic, ICON[ic], 20, on ? C.ink : C.text),
      txt(label, { size: 15, weight: 'Medium', color: on ? C.ink : C.text })
    ]);
  }));
  const spaces = [['Food & recipes', 214, C.accentPink], ['IT & dev', 158, C.primary], ['AI', 96, C.violet],
    ['News & politics', 131, C.accentBlue], ['Fitness', 88, C.navy], ['Science', 64, C.plum]];
  const list = box('Spaces', { dir: 'VERTICAL', gap: 2, fillW: true }, [
    box('Header', { pad: [0, 12, 6, 12] }, [txt('SPACES', { size: 12, weight: 'Medium', color: C.muted, ls: 4 })])
  ].concat(spaces.map(([n, c, col]) => {
    const dot = figma.createEllipse(); dot.resize(8, 8); dot.fills = paint(col); dot.name = 'Dot';
    return box('Space/' + n, { dir: 'HORIZONTAL', gap: 10, align: 'CENTER', h: 36, pad: [0, 12], radius: 12, fillW: true }, [
      dot, txt(n, { size: 14, fillW: true }), txt(String(c), { size: 12, color: C.muted })
    ]);
  })));
  const spacer = box('Spacer', { fillW: true, fillH: true });
  const tg = box('Telegram', { dir: 'HORIZONTAL', gap: 10, align: 'CENTER', pad: 12, radius: 18, fill: C.soft2, fillW: true }, [
    svgIcon('telegram', ICON.telegram, 18, C.primary, true),
    box('Text', { dir: 'VERTICAL', fillW: true }, [
      txt('Telegram bot', { size: 13 }),
      txt('Connected · @ne1ko', { size: 13, color: C.muted })
    ])
  ]);
  tg.findOne((n) => n.type === 'TEXT' && n.characters.startsWith('Connected')).name = 'Telegram status';
  const bar = box('Bar', { radius: 6, h: 6, fill: C.surface, fillW: true, dir: 'NONE', clip: true });
  const prog = figma.createRectangle(); prog.resize(60, 6); prog.cornerRadius = 6; prog.fills = paint(C.primary); prog.name = 'Progress';
  bar.appendChild(prog);
  const progress = box('Processing', { dir: 'VERTICAL', gap: 10, pad: 14, radius: 18, fill: C.bg, fillW: true }, [
    txt('Processed 340 of 1 200', { size: 13, weight: 'Medium' }),
    txt('already searchable', { size: 13, color: C.muted }),
    bar
  ]);
  return box('Sidebar', { dir: 'VERTICAL', gap: 20, pad: [20, 16, 16, 16], w: 248, h: 860, radius: 24, fill: C.surface, shadow: true }, [
    box('Logo', { dir: 'HORIZONTAL', gap: 10, align: 'CENTER', pad: [2, 4] }, [
      box('Mark', { w: 34, h: 34, radius: 10, fill: C.primary, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [txt('M', { size: 16, weight: 'SemiBold', color: C.white })]),
      txt('MemSearch', { size: 18, weight: 'Medium' })
    ]),
    pill('Add video', { name: 'Add video', fill: C.primary, color: C.white, size: 15, h: 48, iconLeft: 'plus', iconSize: 18, fillW: true }),
    nav, list, spacer, tg, progress
  ]);
}

function inst(c, texts) {
  const i = c.createInstance();
  if (texts) Object.keys(texts).forEach((k) => setText(i, k, texts[k]));
  return i;
}

function setText(node, name, value) {
  const t = node.findOne((n) => n.type === 'TEXT' && (n.name === name || n.characters === name));
  if (t) t.characters = value;
}

function button(kind, label, fillW) {
  const i = inst(COMP[kind], { Button: label });
  if (fillW) pending.set(i.id, { h: 'FILL', v: null });
  return i;
}

// ---------- экраны ----------

function screen(name, h, sidebarActive, telegram, mainKids) {
  const sb = COMP.sidebar[sidebarActive].createInstance();
  if (telegram === false) setText(sb, 'Telegram status', 'Not connected yet');
  const main = box('Main', { dir: 'VERTICAL', gap: 20, pad: [4, 0, 0, 0], fillW: true }, mainKids);
  return box(name, { dir: 'HORIZONTAL', gap: 24, pad: 20, w: 1440, h, fill: C.bg, clip: true }, [sb, main]);
}

function searchBar(value, focused) {
  return box('Search', { dir: 'HORIZONTAL', gap: 12, align: 'CENTER', h: 60, pad: [0, 12, 0, 22], radius: 60, fill: C.surface, fillW: true, shadow: true, stroke: focused ? C.primary : undefined, strokeWeight: 2 }, [
    svgIcon('search', ICON.search, 20, focused ? C.primary : C.muted),
    txt(value || 'Describe what was said or shown — “girl with a cat in the kitchen”', { size: 16, color: value ? C.text : C.muted, fillW: true }),
    focused
      ? box('Clear', { w: 36, h: 36, radius: 18, fill: C.soft, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [svgIcon('close', ICON.close, 14, C.ink)])
      : pill('/', { fill: C.soft, color: C.ink, size: 12, h: 24, padX: 8 }),
    pill('Search', { fill: C.primary, color: C.white, size: 14, h: 40, padX: 20 })
  ]);
}

const CARDS = [
  ['clip-11', 'Spiced americano with a cream cap', 'TikTok', '0:25', 'Food & recipes', 'Tag/Pink'],
  ['clip-1', 'Therac-25: how a race condition hurt six patients', 'TikTok', '4:39', 'IT & dev', 'Tag/Violet'],
  ['clip-53', 'What researchers found in AI-written fiction', 'TikTok', '1:25', 'AI', 'Tag/Violet'],
  ['clip-43', 'Street rallies are slowly coming back', 'TikTok', '2:56', 'News & politics', 'Tag/Blue'],
  ['clip-57', 'Sugar-free syrniki, step by step', 'TikTok', '0:49', 'Food & recipes', 'Tag/Pink'],
  ['clip-36', 'An edible laundry capsule made of seaweed', 'TikTok', '1:47', 'Science', 'Tag/Blue'],
  ['clip-60', '“V Tokmachke klassno” — a song breakdown', 'TikTok', '0:21', 'Music', 'Tag/Pink'],
  ['clip-73', 'Full-body workout with dumbbells only', 'TikTok', '0:26', 'Fitness', 'Tag/Blue'],
  ['clip-72', 'Why women gave birth lying down for centuries', 'TikTok', '1:40', 'History', 'Tag/Gray'],
  ['clip-69', 'Potato bake with chicken and mushrooms', 'TikTok', '0:35', 'Food & recipes', 'Tag/Pink'],
  ['clip-64', 'What a monowheel is and how it rides', 'TikTok', '0:12', 'Science', 'Tag/Blue'],
  ['clip-59', 'Crossing potatoes with sushi rolls', 'VK', '1:43', 'Food & recipes', 'Tag/Pink']
];

function videoCard(c) {
  const [img, title, source, dur, space, tag] = c;
  const i = COMP.card.createInstance();
  i.findOne((n) => n.name === 'Thumb').fills = imageFill(img);
  setText(i, 'Title', title);
  const badges = i.findOne((n) => n.name === 'Thumb').findAll((n) => n.type === 'TEXT');
  badges[0].characters = source;
  badges[1].characters = dur;
  const tagNode = i.findOne((n) => n.name === 'Space tag');
  tagNode.swapComponent(COMP[tag]);
  setText(tagNode, 'Space', space);
  return i;
}

function homeScreen() {
  const chips = ['All', 'Food', 'IT', 'AI', 'News', 'Science', 'Fitness'].map((l, k) =>
    inst(k === 0 ? COMP.chipOn : COMP.chipOff, { Food: l }));
  chips[0].findOne((n) => n.name.startsWith('Icon/')).visible = false;
  const filters = box('Filters', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', align: 'CENTER', fillW: true }, [
    box('Spaces', { dir: 'HORIZONTAL', gap: 8 }, chips),
    box('Sort', { dir: 'HORIZONTAL', gap: 8 }, [
      pill('Newest first', { fill: C.surface, stroke: C.primary, strokeOpacity: 0.2, iconRight: 'chevron', iconColor: C.muted }),
      pill('TikTok + VK', { fill: C.surface, stroke: C.primary, strokeOpacity: 0.2, iconRight: 'chevron', iconColor: C.muted })
    ])
  ]);
  const head = box('Heading', { dir: 'HORIZONTAL', gap: 10, align: 'BASELINE' }, [
    txt('All videos', { size: 26, weight: 'Medium', lh: 36, ls: -4, style: 'Title 26' }),
    txt('1 200 videos · 340 searchable', { size: 14, color: C.muted })
  ]);
  const grid = box('Grid', { dir: 'HORIZONTAL', wrap: true, gap: 16, rowGap: 20, fillW: true }, CARDS.map(videoCard));
  return screen('Desktop — Home', 1040, 'Home', true, [searchBar(), filters, head, grid]);
}

function searchScreen() {
  const kinds = { Speech: [C.soft, C.ink], 'On screen': [C.pinkBg, C.pink], Caption: [C.blueBg, C.blue] };
  const results = [
    ['clip-57', 'Sugar-free syrniki, step by step', 'Speech', '0:12', 'TikTok · 0:49', '“today I’m making syrniki without any sugar — just cottage cheese, an egg and…”', true],
    ['clip-66', 'Healthy cinnamon rolls', 'On screen', '0:04', 'TikTok · 1:21', '“Dough: cottage cheese 300 g, 3 eggs, baking powder…”', false],
    ['clip-69', 'Potato bake with chicken and mushrooms', 'Caption', '—', 'TikTok · 0:35', '“Ingredients: potatoes, chicken, cottage cheese sauce, mushrooms…”', false],
    ['clip-25', 'Gnocchi for dinner', 'Speech', '0:41', 'TikTok · 1:07', '“the secret is a spoon of cottage cheese in the dough…”', false]
  ].map(([img, title, kind, at, meta, quote, active]) => box('Result', {
    dir: 'HORIZONTAL', gap: 16, pad: 12, radius: 20, fill: C.surface, fillW: true,
    stroke: active ? C.primary : undefined, strokeWeight: 2
  }, [
    thumb(img, 96, 171, 14, [{ text: at, bottom: true }]),
    box('Info', { dir: 'VERTICAL', gap: 8, pad: [4, 0], fillW: true }, [
      box('Meta', { dir: 'HORIZONTAL', gap: 8, align: 'CENTER' }, [
        pill(kind, { fill: kinds[kind][0], color: kinds[kind][1], size: 12, h: 22, padX: 9 }),
        txt(meta, { size: 12, color: C.muted })
      ]),
      txt(title, { size: 16, weight: 'Medium', lh: 22, fillW: true }),
      txt(quote, { size: 14, color: C.body, lh: 20, fillW: true })
    ])
  ]));
  const list = box('Results', { dir: 'VERTICAL', gap: 12, fillW: true }, results);

  const timeline = box('Timeline', { dir: 'NONE', h: 12, w: 388, fillW: true });
  const track = figma.createRectangle(); track.resize(388, 6); track.y = 3; track.cornerRadius = 6; track.fills = paint(C.grayBg); track.name = 'Track';
  timeline.appendChild(track);
  [[0.25, C.primary], [0.62, C.accentPink]].forEach(([p, col]) => {
    const d = figma.createEllipse(); d.resize(12, 12); d.x = 388 * p; d.y = 0; d.fills = paint(col);
    d.strokes = paint(C.surface); d.strokeWeight = 3; d.strokeAlign = 'OUTSIDE'; d.name = 'Match';
    timeline.appendChild(d);
  });
  const player = thumb('clip-57', 388, 560, 18, []);
  const play = box('Play', { w: 64, h: 64, radius: 32, fill: C.surface, opacity: 0.9, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [svgIcon('play', ICON.play, 22, C.primary, true)]);
  player.appendChild(play); play.x = 162; play.y = 248;
  const tags = box('Tags', { dir: 'HORIZONTAL', gap: 6, wrap: true, fillW: true }, [
    pill('Food & recipes', { fill: C.pinkBg, color: C.pink, size: 12, h: 24, padX: 10 }),
    pill('#syrniki', { fill: C.grayBg, color: C.body, size: 12, h: 24, padX: 10, weight: 'Regular' }),
    pill('#cottage cheese', { fill: C.grayBg, color: C.body, size: 12, h: 24, padX: 10, weight: 'Regular' }),
    pill('#no sugar', { fill: C.grayBg, color: C.body, size: 12, h: 24, padX: 10, weight: 'Regular' })
  ]);
  const preview = box('Preview', { dir: 'VERTICAL', gap: 14, pad: 16, radius: 24, fill: C.surface, w: 420 }, [
    player, timeline,
    box('Times', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', fillW: true }, [
      txt('0:00', { size: 12, color: C.muted }), txt('2 matches', { size: 12, color: C.muted }), txt('0:49', { size: 12, color: C.muted })
    ]),
    txt('Sugar-free syrniki, step by step', { size: 18, weight: 'Medium', lh: 25, ls: -4, fillW: true }),
    txt('A recipe for cottage-cheese pancakes without sugar: the dough, how much flour to add and how to fry them so they keep their shape.', { size: 14, color: C.body, lh: 20, fillW: true }),
    tags,
    box('Actions', { dir: 'HORIZONTAL', gap: 8, fillW: true }, [button('btnPrimary', 'Open in TikTok', true), button('btnSecondary', 'Copy link', true)])
  ]);
  const head = box('Heading', { dir: 'HORIZONTAL', gap: 10, align: 'BASELINE' }, [
    txt('4 videos found', { size: 26, weight: 'Medium', lh: 36, ls: -4, style: 'Title 26' }),
    txt('in 0.4 s · by speech, on-screen text and captions', { size: 14, color: C.muted })
  ]);
  const body = box('Body', { dir: 'HORIZONTAL', gap: 24, fillW: true }, [list, preview]);
  return screen('Desktop — Search results', 1080, 'Home', true, [searchBar('cottage cheese recipe without sugar', true), head, body]);
}

function spacesScreen() {
  const data = [
    ['Food & recipes', 214, C.accentPink, ['clip-11', 'clip-57', 'clip-69'], '#syrniki #pp #dinner', true],
    ['IT & dev', 158, C.primary, ['clip-1', 'clip-53', 'clip-90'], '#frontend #bugs #career', false],
    ['News & politics', 131, C.accentBlue, ['clip-43', 'clip-58', 'clip-72'], '#rallies #elections', false],
    ['AI', 96, C.violet, ['clip-53', 'clip-1', 'clip-60'], '#llm #music #research', false],
    ['Fitness', 88, C.navy, ['clip-73', 'clip-59', 'clip-57'], '#fullbody #protein', true],
    ['Science', 64, C.plum, ['clip-36', 'clip-64', 'clip-58'], '#bioplastic #transport', false],
    ['Cooking experiments', 41, C.accentPink, ['clip-59', 'clip-25', 'clip-66'], '#potato #gnocchi', false],
    ['Music', 37, C.primary, ['clip-60', 'clip-90', 'clip-72'], '#noize #lyrics', false]
  ];
  const cards = data.map(([name, count, col, pics, tags, edited]) => {
    const dot = figma.createEllipse(); dot.resize(10, 10); dot.fills = paint(col); dot.name = 'Dot';
    return box('Space card', { dir: 'VERTICAL', gap: 12, pad: 12, radius: 24, fill: C.surface, w: 270 }, [
      box('Covers', { dir: 'HORIZONTAL', gap: 6 }, pics.map((p, k) => {
        const t = thumb(p, 78, 121, 6, []);
        t.topLeftRadius = t.bottomLeftRadius = k === 0 ? 14 : 6;
        t.topRightRadius = t.bottomRightRadius = k === 2 ? 14 : 6;
        return t;
      })),
      box('Info', { dir: 'HORIZONTAL', gap: 10, pad: [0, 4, 4, 4], fillW: true }, [
        box('DotWrap', { pad: [6, 0, 0, 0] }, [dot]),
        box('Text', { dir: 'VERTICAL', gap: 2, fillW: true }, [
          txt(name, { size: 16, weight: 'Medium', lh: 22 }),
          txt(count + ' videos · ' + tags, { size: 13, color: C.muted, fillW: true })
        ]),
        inst(COMP[edited ? 'Tag/Violet' : 'Tag/Gray'], { Space: edited ? 'Edited' : 'Auto' })
      ])
    ]);
  });
  const head = box('Header', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', align: 'CENTER', fillW: true }, [
    box('Title', { dir: 'VERTICAL', gap: 2 }, [
      txt('Spaces', { size: 28, weight: 'Medium', lh: 39, ls: -4, style: 'Title 28' }),
      txt('MemSearch groups your videos by topic automatically. Rename a space or move a video — we’ll keep your changes.', { size: 14, color: C.muted })
    ]),
    pill('Sort: largest first', { fill: C.surface, stroke: C.primary, strokeOpacity: 0.2, iconRight: 'chevron', iconColor: C.muted, h: 40, size: 14 })
  ]);
  return screen('Desktop — Spaces', 900, 'Spaces', true, [head, box('Grid', { dir: 'HORIZONTAL', wrap: true, gap: 16, fillW: true }, cards)]);
}

function stat(n, label) {
  return box('Stat', { dir: 'VERTICAL', gap: 2, pad: 16, radius: 20, fill: C.surface, fillW: true }, [
    txt(n, { size: 26, weight: 'Medium', lh: 36, ls: -4 }), txt(label, { size: 13, color: C.muted })
  ]);
}

function progressBar(pct, h, track) {
  const bar = box('Progress', { dir: 'NONE', h, w: 300, radius: h, fill: track, clip: true, fillW: true });
  const r = figma.createRectangle(); r.resize(Math.round(300 * pct), h); r.cornerRadius = h; r.fills = paint(C.primary); r.name = 'Value';
  r.constraints = { horizontal: 'SCALE', vertical: 'MIN' };
  bar.appendChild(r);
  return bar;
}

function profileScreen() {
  const head = box('Header', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', align: 'CENTER', h: 60, fillW: true }, [
    txt('Profile', { size: 28, weight: 'Medium', lh: 39, ls: -4, style: 'Title 28' }),
    pill('Private collection', { fill: C.soft, color: C.ink, iconLeft: 'lock', h: 32, padX: 12 })
  ]);
  const user = box('User', { dir: 'HORIZONTAL', gap: 16, align: 'CENTER', pad: 20, radius: 24, fill: C.surface, fillW: true }, [
    box('Avatar', { w: 56, h: 56, radius: 28, fill: C.primary, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [txt('N', { size: 22, weight: 'Medium', color: C.white })]),
    box('Name', { dir: 'VERTICAL', gap: 2, fillW: true }, [txt('ne1ko', { size: 20, weight: 'Medium' }), txt('you@example.com', { size: 14, color: C.muted })]),
    button('btnOutline', 'Edit')
  ]);
  const stats = box('Stats', { dir: 'HORIZONTAL', gap: 12, fillW: true }, [stat('1 200', 'videos'), stat('340', 'processed'), stat('12', 'spaces')]);
  const proc = box('Processing', { dir: 'VERTICAL', gap: 12, pad: [18, 20], radius: 20, fill: C.surface, fillW: true }, [
    txt('Processed 340 of 1 200 — already searchable', { size: 14, weight: 'Medium' }),
    progressBar(0.28, 8, C.soft),
    txt('About 40 minutes left. You can search while we work.', { size: 13, color: C.muted })
  ]);
  const rows = box('Settings', { dir: 'VERTICAL', pad: 8, radius: 24, fill: C.surface, fillW: true }, [
    ['All videos', 'Browse full library (1 200)'], ['Import from TikTok / VK', 'Upload your favorites archive'], ['Language & Privacy', 'English · Private account']
  ].map(([t, s]) => box('Row', { dir: 'HORIZONTAL', gap: 12, align: 'CENTER', pad: [14, 12], radius: 16, fillW: true }, [
    box('Text', { dir: 'VERTICAL', gap: 2, fillW: true }, [txt(t, { size: 15, weight: 'Medium' }), txt(s, { size: 13, color: C.muted })]),
    box('Go', { w: 28, h: 28, radius: 14, fill: C.soft, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [svgIcon('arrow', ICON.arrow, 14, C.ink)])
  ])));
  const left = box('Left', { dir: 'VERTICAL', gap: 16, fillW: true }, [user, stats, proc, rows]);

  const steps = box('Steps', { dir: 'VERTICAL', pad: 6, radius: 20, fill: C.soft2, fillW: true }, [
    ['1', 'Open @MemSearchBot in Telegram', 'Use the button below or scan the code'],
    ['2', 'Tap Start', 'The bot links to this collection'],
    ['3', 'Forward any video link', 'Share TikTok / VK videos to the bot']
  ].map(([n, t, s]) => box('Step', { dir: 'HORIZONTAL', gap: 12, align: 'CENTER', pad: [10, 12], fillW: true }, [
    box('Num', { w: 28, h: 28, radius: 14, fill: C.surface, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [txt(n, { size: 13, weight: 'SemiBold', color: C.ink })]),
    box('Text', { dir: 'VERTICAL', gap: 1, fillW: true }, [txt(t, { size: 15, weight: 'Medium' }), txt(s, { size: 13, color: C.muted })])
  ])));
  const code = box('Code', { dir: 'HORIZONTAL', gap: 16, align: 'CENTER', pad: 16, radius: 20, stroke: C.primary, strokeOpacity: 0.35, strokeWeight: 1.5, dashed: true, fillW: true }, [
    box('Text', { dir: 'VERTICAL', gap: 2, fillW: true }, [
      txt('Or send this code to the bot', { size: 13, color: C.muted }),
      txt('MS-4827', { size: 28, weight: 'Medium', lh: 39, ls: 2 }),
      txt('Expires in 09:41', { size: 12, color: C.muted })
    ]),
    box('Copy', { w: 44, h: 44, radius: 22, fill: C.soft, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [svgIcon('copy', ICON.copy, 18, C.ink)])
  ]);
  const other = (t, s, right) => box('Source', { dir: 'HORIZONTAL', gap: 12, align: 'CENTER', pad: [8, 0], fillW: true }, [
    box('Text', { dir: 'VERTICAL', gap: 1, fillW: true }, [txt(t, { size: 15, weight: 'Medium' }), txt(s, { size: 13, color: C.muted })]), right
  ]);
  const divider = box('Divider', { h: 1, fill: C.grayBg, fillW: true });
  const tg = box('Connect Telegram', { dir: 'VERTICAL', gap: 18, pad: 24, radius: 24, fill: C.surface, fillW: true }, [
    box('Head', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', align: 'CENTER', fillW: true }, [
      txt('Connect Telegram', { size: 22, weight: 'Medium', lh: 31, ls: -4 }),
      pill('@MemSearchBot', { fill: C.blueBg, color: C.blue, size: 12, h: 26, padX: 10 })
    ]),
    txt('Forward TikTok or VK videos to our bot — they appear in your collection and become searchable in about a minute.', { size: 14, color: C.body, lh: 20, fillW: true }),
    steps, code,
    box('Actions', { dir: 'HORIZONTAL', gap: 10, fillW: true }, [button('btnPrimary', 'Open @MemSearchBot', true), button('btnSecondary', 'Copy link')]),
    txt('Telegram doesn’t open? It may need a VPN.', { size: 13, color: C.muted, align: 'CENTER', fillW: true }),
    divider,
    other('Browser extension', 'Last import 2 days ago', pill('Active', { fill: C.soft, color: C.ink, h: 30, padX: 12 })),
    other('Share on Android', 'Add MemSearch to the share menu', pill('Install', { fill: C.surface, stroke: C.primary, strokeOpacity: 0.2, h: 32 }))
  ]);
  return screen('Desktop — Profile + Connect Telegram', 900, 'Profile', false, [head, box('Columns', { dir: 'HORIZONTAL', gap: 24, fillW: true }, [left, tg])]);
}

function logo() {
  return box('Logo', { dir: 'HORIZONTAL', gap: 10, align: 'CENTER' }, [
    box('Mark', { w: 34, h: 34, radius: 10, fill: C.primary, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [txt('M', { size: 16, weight: 'SemiBold', color: C.white })]),
    txt('MemSearch', { size: 18, weight: 'Medium' })
  ]);
}

function field(label, placeholder, o) {
  o = o || {};
  const input = box('Input', { dir: 'HORIZONTAL', align: 'CENTER', h: 52, pad: [0, 8, 0, 20], radius: 60, fill: o.fill || C.surface, fillW: true }, [
    txt(placeholder, { size: 15, color: C.muted, fillW: true }),
    o.eye ? box('Eye', { w: 40, h: 40, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [svgIcon('eye', ICON.eye, 18, C.muted)]) : null
  ].filter(Boolean));
  const labelRow = o.link
    ? box('Label', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', fillW: true }, [txt(label, { size: 13, weight: 'Medium' }), txt(o.link, { size: 13, color: C.ink })])
    : txt(label, { size: 13, weight: 'Medium' });
  const kids = [labelRow, input];
  if (o.hint) kids.push(box('Hint', { pad: [0, 0, 0, 20] }, [txt(o.hint, { size: 12, color: C.muted })]));
  return box('Field/' + label, { dir: 'VERTICAL', gap: 8, fillW: true }, kids);
}

function authScreen(name, signup) {
  const example = signup
    ? ['clip-73', '“girl in a gym with neon light”', 'Found in frame · 0:12', 'Save videos in two taps', 'Forward a link to @MemSearchBot or tap Share in TikTok and VK — the video becomes searchable in about a minute.']
    : ['clip-11', '“espresso with a cream cap”', 'Found in speech · 0:07', 'Find any saved video', 'Describe what was said or shown in the frame — MemSearch finds the exact clip in your TikTok and VK favorites.'];
  const preview = box('Example', { dir: 'VERTICAL', gap: 12, pad: 14, radius: 28, fill: C.surface, w: 380, shadow: true }, [
    box('Query', { dir: 'HORIZONTAL', gap: 10, align: 'CENTER', h: 44, pad: [0, 16], radius: 60, fill: C.soft, fillW: true }, [
      svgIcon('search', ICON.search, 16, C.ink), txt(example[1], { size: 14, color: C.ink })
    ]),
    thumb(example[0], 352, 387, 20, [{ text: example[2], bottom: true }])
  ]);
  const left = box('Value', { dir: 'VERTICAL', gap: 32, pad: [40, 48], radius: 28, fill: C.lilac, fillW: true, fillH: true }, [
    logo(),
    box('Center', { dir: 'HORIZONTAL', justify: 'CENTER', align: 'CENTER', fillW: true, fillH: true }, [preview]),
    box('Copy', { dir: 'VERTICAL', gap: 8, w: 460 }, [
      txt(example[3], { size: 28, weight: 'Medium', lh: 39, ls: -4, fillW: true }),
      txt(example[4], { size: 16, color: C.body, lh: 22, fillW: true })
    ])
  ]);
  const formKids = [
    txt(signup ? 'Create account' : 'Welcome back', { size: 32, weight: 'Medium', lh: 42, ls: -4, style: 'Display 32' }),
    box('Sub', { pad: [0, 0, 10, 0] }, [txt(signup ? 'Keep your collection on all devices.' : 'Sign in to your collection.', { size: 15, color: C.muted })]),
    field('Email', 'you@example.com'),
    signup ? field('Password', 'Min. 8 characters', { eye: true, hint: 'At least 8 characters' }) : field('Password', 'Min. 8 characters', { eye: true, link: 'Forgot password?' }),
    box('Gap', { h: 6, fillW: true }),
    button('btnPrimary', signup ? 'Create account' : 'Sign in', true),
    box('Or', { dir: 'HORIZONTAL', gap: 12, align: 'CENTER', fillW: true }, [
      box('Line', { h: 1, fill: C.lilac, fillW: true }), txt('or', { size: 13, color: C.muted }), box('Line', { h: 1, fill: C.lilac, fillW: true })
    ]),
    pill('Continue with Telegram', { fill: C.surface, color: C.text, size: 16, h: 52, iconLeft: 'telegram', iconFilled: true, iconSize: 18, fillW: true }),
    box('Switch', { dir: 'HORIZONTAL', justify: 'CENTER', gap: 4, pad: [18, 0, 0, 0], fillW: true }, [
      txt(signup ? 'Have an account?' : 'No account?', { size: 14, color: C.muted }),
      txt(signup ? 'Sign in' : 'Sign up', { size: 14, weight: 'Medium', color: C.ink })
    ])
  ];
  const tgButton = formKids[7];
  tgButton.findOne((n) => n.name === 'Icon/telegram').findAll((n) => 'fills' in n).forEach((n) => { if (n.fills.length) n.fills = paint(C.navy); });
  const form = box('Form', { dir: 'VERTICAL', gap: 14, w: 400 }, formKids);
  const right = box('Form side', { dir: 'HORIZONTAL', justify: 'CENTER', align: 'CENTER', pad: [40, 24], fillW: true, fillH: true }, [form]);
  return box(name, { dir: 'HORIZONTAL', gap: 20, pad: 20, w: 1440, h: 900, fill: C.bg }, [left, right]);
}

function centeredCard(name, kids) {
  const card = box('Card', { dir: 'VERTICAL', gap: 14, pad: 40, radius: 28, fill: C.surface, w: 460, shadow: true }, kids);
  return box(name, { dir: 'VERTICAL', gap: 24, pad: [28, 40, 40, 40], w: 1440, h: 900, fill: C.bg }, [
    logo(),
    box('Center', { dir: 'HORIZONTAL', justify: 'CENTER', align: 'CENTER', fillW: true, fillH: true }, [card])
  ]);
}

function roundIcon(ic, size) {
  return box('Icon button', { w: size, h: size, radius: size / 2, fill: C.soft, dir: 'HORIZONTAL', align: 'CENTER', justify: 'CENTER' }, [svgIcon(ic, ICON[ic], size * 0.42, C.ink)]);
}

function forgotScreen() {
  return centeredCard('Desktop — Forgot password', [
    roundIcon('back', 44),
    txt('Forgot password?', { size: 32, weight: 'Medium', lh: 42, ls: -4, style: 'Display 32' }),
    box('Sub', { pad: [0, 0, 8, 0], fillW: true }, [txt('Enter the email you signed up with — we’ll send a reset link.', { size: 15, color: C.muted, lh: 21, fillW: true })]),
    field('Email', 'you@example.com', { fill: C.soft2 }),
    box('Gap', { h: 4, fillW: true }),
    button('btnPrimary', 'Send link', true),
    box('Switch', { dir: 'HORIZONTAL', justify: 'CENTER', gap: 4, pad: [10, 0, 0, 0], fillW: true }, [
      txt('Remembered it?', { size: 14, color: C.muted }), txt('Sign in', { size: 14, weight: 'Medium', color: C.ink })
    ])
  ]);
}

function checkEmailScreen() {
  const resend = pill('Resend in 0:45', { fill: C.grayBg, color: C.muted, size: 16, h: 52, fillW: true });
  return centeredCard('Desktop — Check your email', [
    roundIcon('mail', 56),
    txt('Check your email', { size: 32, weight: 'Medium', lh: 42, ls: -4, style: 'Display 32' }),
    box('Sub', { pad: [0, 0, 8, 0], fillW: true }, [txt('We sent a link to you@example.com. It works for 30 minutes.', { size: 15, color: C.muted, lh: 21, fillW: true })]),
    button('btnPrimary', 'Open mail app', true),
    resend,
    box('Switch', { dir: 'HORIZONTAL', justify: 'CENTER', gap: 4, pad: [10, 0, 0, 0], fillW: true }, [
      txt('Wrong email?', { size: 14, color: C.muted }), txt('Change', { size: 14, weight: 'Medium', color: C.ink })
    ])
  ]);
}

function onboardingScreen() {
  const dots = box('Steps', { dir: 'HORIZONTAL', gap: 6, align: 'CENTER' }, [8, 8, 24].map((w, k) => box('Dot', { w, h: 6, radius: 3, fill: k === 2 ? C.primary : C.violet })));
  const header = box('Header', { dir: 'HORIZONTAL', justify: 'SPACE_BETWEEN', align: 'CENTER', fillW: true }, [
    logo(), box('Right', { dir: 'HORIZONTAL', gap: 16, align: 'CENTER' }, [dots, txt('Skip', { size: 14, color: C.body })])
  ]);
  const links = box('Textarea', { dir: 'VERTICAL', pad: [16, 20], radius: 22, fill: C.soft2, h: 120, fillW: true }, [
    txt('https://vt.tiktok.com/ZS8k2Hq7/\nhttps://vk.com/clip-219199731_456239320', { size: 15, lh: 22, fillW: true })
  ]);
  const form = box('Add form', { dir: 'VERTICAL', gap: 16, pad: 40, radius: 28, fill: C.surface, fillW: true, fillH: true }, [
    txt('Add your first video', { size: 32, weight: 'Medium', lh: 42, ls: -4, style: 'Display 32' }),
    txt('Paste a TikTok or VK link — or up to 10 at once, one per line. Only you see your collection; we never make it public.', { size: 16, color: C.body, lh: 22, fillW: true }),
    box('Gap', { h: 8, fillW: true }),
    txt('Video links', { size: 13, weight: 'Medium' }),
    links,
    txt('2 links · we’ll make them searchable in about a minute', { size: 13, color: C.muted }),
    box('Spacer', { fillW: true, fillH: true }),
    box('Actions', { dir: 'HORIZONTAL', gap: 10, fillW: true }, [button('btnPrimary', 'Add 2 videos', true), button('btnSecondary', 'I’ll do it later', true)])
  ]);
  const tone = { iPhone: [C.primary, C.white], Android: [C.pinkBg, C.pink], Computer: [C.blueBg, C.blue], 'Any device': [C.soft, C.ink] };
  const ways = box('Ways', { dir: 'VERTICAL', gap: 14, pad: 40, radius: 28, fill: C.lilac, w: 440, fillH: true }, [
    box('Title', { pad: [0, 0, 6, 0] }, [txt('Save videos in two taps', { size: 22, weight: 'Medium', lh: 31, ls: -4 })])
  ].concat([
    ['iPhone', 'Share via Telegram', 'Share → Telegram → forward to @MemSearchBot'],
    ['Android', 'Direct share menu', 'Tap Share → MemSearch right inside TikTok or VK'],
    ['Computer', 'Browser extension', 'Move all your favorites at once — one click on the TikTok or VK page'],
    ['Any device', 'Paste up to 10 links', 'Use the Add video button anywhere in the app']
  ].map(([b, t, s]) => box('Way', { dir: 'VERTICAL', gap: 6, pad: [16, 18], radius: 20, fill: C.surface, fillW: true }, [
    pill(b, { fill: tone[b][0], color: tone[b][1], size: 11, h: 20, padX: 8 }),
    txt(t, { size: 16, weight: 'Medium' }),
    txt(s, { size: 13, color: C.muted, lh: 18, fillW: true })
  ]))));
  const body = box('Body', { dir: 'HORIZONTAL', gap: 24, w: 1120, fillH: true }, [form, ways]);
  return box('Desktop — Add your first video', { dir: 'VERTICAL', gap: 28, pad: [28, 40, 40, 40], w: 1440, h: 900, fill: C.bg, align: 'CENTER' }, [header, body]);
}

// ---------- запуск ----------

async function loadFonts() {
  const styles = ['Regular', 'Medium', 'SemiBold'];
  try {
    await Promise.all(styles.map((s) => figma.loadFontAsync({ family: 'Golos Text', style: s })));
    FAMILY = 'Golos Text';
  } catch (e) {
    await Promise.all(styles.map((s) => figma.loadFontAsync({ family: 'Inter', style: s === 'SemiBold' ? 'Semi Bold' : s })));
    FAMILY = 'Inter';
    figma.notify('Golos Text недоступен — использую Inter');
  }
}

async function main() {
  await loadFonts();
  await makeStyles();
  const page = figma.createPage();
  page.name = 'Desktop — MemSearch';
  await figma.setCurrentPageAsync(page);

  const comps = buildComponents(page);
  const screens = [
    homeScreen(), searchScreen(), spacesScreen(), profileScreen(),
    authScreen('Desktop — Sign in', false), authScreen('Desktop — Create account', true),
    forgotScreen(), checkEmailScreen(), onboardingScreen()
  ];
  const GAP = 120;
  screens.forEach((s, k) => {
    page.appendChild(s);
    s.x = (k % 3) * (1440 + GAP);
    s.y = Math.floor(k / 3) * (1080 + 200);
  });
  comps.x = 3 * (1440 + GAP);
  comps.y = 0;
  figma.viewport.scrollAndZoomIntoView(screens);
  figma.closePlugin('MemSearch: 9 экранов и компоненты на странице «Desktop — MemSearch»');
}

main().catch((e) => {
  figma.closePlugin('Ошибка: ' + (e && e.message ? e.message : e));
});
