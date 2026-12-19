// Page read: the visible text in reading order, with each interactive element marked [N] where it appears.
// Elements are kept in window.__pc so actions can target them by N. Same-origin frames are read inline, their elements
// numbered like the page's own; a cross-origin frame is one line naming it. With opts.files, file inputs are listed even
// when a styled button hides them. Returns {url, title, text, elements, scroll}.
(opts = {}) => {
  const INTERACTIVE = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],' +
    '[role=checkbox],[role=radio],[role=menuitem],[role=option],[role=switch],[role=combobox],[role=searchbox],' +
    '[role=textbox],[contenteditable=""],[contenteditable=true],[onclick]';
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'META', 'LINK', 'svg', 'SVG']);
  const BLOCK = new Set(['P', 'DIV', 'LI', 'UL', 'OL', 'TR', 'TABLE', 'SECTION', 'ARTICLE', 'HEADER', 'FOOTER', 'NAV',
    'MAIN', 'ASIDE', 'FORM', 'FIELDSET', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'BR', 'HR', 'DL', 'DT', 'DD', 'BLOCKQUOTE',
    'PRE', 'FIGURE', 'FIGCAPTION', 'LABEL', 'CAPTION', 'TBODY', 'THEAD']);
  const W = innerWidth, H = innerHeight;
  const els = [], meta = [], out = [];
  let len = 0, last = '\n';
  const emit = (s) => {
    if (s === '\n' && last === '\n') return;
    if (last === '\n' || last === ' ') s = s.replace(/^ +/, '');
    if (!s) return;
    out.push(s); len += s.length; last = s[s.length - 1];
  };
  const clip = (s, n) => (s.length > n ? s.slice(0, n) + '…' : s);
  const fieldLabel = (el) => {
    const l = (el.labels && el.labels[0] && el.labels[0].innerText) || el.getAttribute('aria-label') ||
      el.placeholder || el.title || el.name || el.id || '';
    return clip(String(l).replace(/\s+/g, ' ').trim(), 60);
  };
  // A field only the caller's credential store fills (password, card, one-time code): browser.SECRET_JS, run in
  // every document from its start.
  const secret = window.__pcSecret || (() => '');
  const describe = (el) => {
    const tag = el.tagName;
    if (tag === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox' || t === 'radio') return ` ${t}${el.checked ? ' checked' : ''} "${fieldLabel(el)}"`;
      if (t === 'submit' || t === 'button') return ` button "${clip(el.value || fieldLabel(el), 60)}"`;
      // A secret's value never leaves the page: the model, the notes and the saved page reads only learn it is filled
      // (and every screenshot draws it masked: browser.MASK_JS).
      const kind = secret(el);
      const value = !el.value ? '' : kind ? ' value="(filled)"' : ` value="${clip(el.value, 80)}"`;
      return ` input ${kind || t} "${fieldLabel(el)}"${value}`;
    }
    if (tag === 'TEXTAREA') return ` textarea "${fieldLabel(el)}"${el.value ? ` value="${clip(el.value, 80)}"` : ''}`;
    if (tag === 'SELECT') {
      const opts = Array.from(el.options).slice(0, 30).map((o) => (o.selected ? '*' : '') + clip(o.text.trim(), 30));
      return ` select "${fieldLabel(el)}": ${opts.join('|')}`;
    }
    if (el.isContentEditable) return ` editable "${fieldLabel(el)}"`;
    // A link whose tooltip names something other than its text (e.g. "Italian" -> "Italian cuisine").
    const title = tag === 'A' && el.title ? el.title.trim() : '';
    if (title && title.toLowerCase() !== el.innerText.trim().toLowerCase()) return `→${clip(title, 50)}`;
    return '';
  };
  const leaf = (el) => ['INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName);
  // What an element shows only as a drawing (an icon, stars): its label or rating class, for elements with no text
  // of their own. Image alt text is left out: in listings it repeats the title link beside the image.
  const drawn = (el) => {
    if (el.textContent.trim()) return '';
    const cls = typeof el.className === 'string' ? el.className : '';
    const said = el.getAttribute('aria-label') || (el.matches(INTERACTIVE) && el.getAttribute('title')) ||
      (/rating|stars?\b/i.test(cls) ? cls : '');
    return said ? clip(said.replace(/\s+/g, ' ').trim(), 80) : '';
  };
  // A frame's content, at the frame's place on the page (ox, oy: where the frame's viewport starts).
  const frame = (el, ox, oy) => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    const doc = el.contentDocument, body = doc && (doc.body || doc.documentElement);
    emit('\n');
    if (body) walk(body, ox + r.x + el.clientLeft, oy + r.y + el.clientTop);
    else if (/^https?:/.test(el.src)) { const u = new URL(el.src); emit(`[frame: ${clip(u.origin + u.pathname, 100)}]`); }
    emit('\n');
  };
  const walk = (node, ox = 0, oy = 0) => {
    if (node.nodeType === 3) {
      // A text node of only whitespace still separates words ("First<span>&nbsp;</span>appeared").
      emit(node.textContent.replace(/\s+/g, ' '));
      return;
    }
    if (node.nodeType !== 1 || SKIP.has(node.tagName)) return;
    const el = node;
    if (opts.files && el.tagName === 'INPUT' && (el.type || '').toLowerCase() === 'file') {   // often hidden: listed anyway
      const i = els.length, r = el.getBoundingClientRect();
      els.push(el);
      meta.push({ i, tag: 'input', x: Math.round(ox + r.x), y: Math.round(oy + r.y), w: 0, h: 0, inView: false, at: len });
      const chosen = el.files && el.files.length ? ` value="${clip(Array.from(el.files).map((f) => f.name).join(', '), 80)}"` : '';
      return emit(`[${i} input file "${fieldLabel(el)}"${chosen}]`);
    }
    // display: contents has no box of its own, so checkVisibility() is false, yet its children show.
    if (el.checkVisibility && !el.checkVisibility() &&
        (el.ownerDocument.defaultView || window).getComputedStyle(el).display !== 'contents') return;
    if (el.tagName === 'IFRAME' || el.tagName === 'FRAME') return frame(el, ox, oy);
    const block = BLOCK.has(el.tagName);
    if (block) emit('\n');
    if (/^H[1-6]$/.test(el.tagName)) emit('#'.repeat(+el.tagName[1]) + ' ');
    if (el.tagName === 'TD' || el.tagName === 'TH') emit(' ');   // table cells stay apart
    // A picture with alt text that no link or button holds (one shown to hover over, say) is numbered, so it can be
    // named; one inside a link is left out, as its alt text repeats the link beside it in listings.
    const picture = el.tagName === 'IMG' && (el.alt || '').trim() && !el.parentElement?.closest(INTERACTIVE);
    if (picture || el.matches(INTERACTIVE)) {
      const r = el.getBoundingClientRect();
      if (r.width >= 1 && r.height >= 1) {
        const i = els.length;
        els.push(el);
        const x = ox + r.x, y = oy + r.y;
        meta.push({ i, tag: el.tagName.toLowerCase(), x: Math.round(x + r.width / 2), y: Math.round(y + r.height / 2),
          w: Math.round(r.width), h: Math.round(r.height),
          inView: y + r.height > 0 && y < H && x + r.width > 0 && x < W, at: len });
        const d = leaf(el) ? '' : drawn(el);
        // A control's state, when it has one: disabled (clicking it does nothing), or a menu or section open or shut.
        const exp = el.getAttribute('aria-expanded');
        const state = (el.disabled || el.getAttribute('aria-disabled') === 'true' ? ' disabled' : '') +
          (exp === 'true' ? ' expanded' : exp === 'false' ? ' collapsed' : '');
        emit(picture ? `[${i} img "${clip(el.alt.replace(/\s+/g, ' ').trim(), 60)}"]` :
          `[${i}${describe(el)}${d ? ` "${d}"` : ''}${state}]`);
        if (picture) return;
        if (leaf(el) || d) return;
      }
    } else {
      const d = drawn(el);
      if (d) { emit(`(${d})`); return; }
    }
    if (el.shadowRoot) for (const c of el.shadowRoot.childNodes) walk(c, ox, oy);
    for (const c of el.childNodes) walk(c, ox, oy);
    if (block) emit('\n');
  };
  const root = document.body || document.documentElement;   // null while a page swaps its document out
  if (root) walk(root);
  window.__pc = els;
  const asked = window.__pcAsked || [];   // window.close() or print() since the last read (stubbed: SAME_TAB_JS)
  window.__pcAsked = [];
  const text = out.join('');
  return { url: location.href, title: document.title, text, elements: meta, asked,
    scroll: { y: Math.round(scrollY), height: Math.round(document.documentElement?.scrollHeight || 0), viewport: H } };
}
