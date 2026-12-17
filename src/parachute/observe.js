// Page read: the visible text in reading order, with each interactive element marked [N] where it appears.
// Elements are kept in window.__pc so actions can target them by N. Returns {url, title, text, elements, scroll}.
() => {
  const INTERACTIVE = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=tab],' +
    '[role=checkbox],[role=radio],[role=menuitem],[role=option],[role=switch],[role=combobox],[role=searchbox],' +
    '[role=textbox],[contenteditable=""],[contenteditable=true],[onclick]';
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'META', 'LINK', 'svg', 'SVG', 'IFRAME']);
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
  const describe = (el) => {
    const tag = el.tagName;
    if (tag === 'INPUT') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox' || t === 'radio') return ` ${t}${el.checked ? ' checked' : ''} "${fieldLabel(el)}"`;
      if (t === 'submit' || t === 'button') return ` button "${clip(el.value || fieldLabel(el), 60)}"`;
      // A password's value never leaves the page: the model, the notes and the saved page reads only learn it is filled.
      const value = !el.value ? '' : t === 'password' ? ' value="(filled)"' : ` value="${clip(el.value, 80)}"`;
      return ` input ${t} "${fieldLabel(el)}"${value}`;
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
  const walk = (node) => {
    if (node.nodeType === 3) {
      // A text node of only whitespace still separates words ("First<span>&nbsp;</span>appeared").
      emit(node.textContent.replace(/\s+/g, ' '));
      return;
    }
    if (node.nodeType !== 1 || SKIP.has(node.tagName)) return;
    const el = node;
    // display: contents has no box of its own, so checkVisibility() is false, yet its children show.
    if (el.checkVisibility && !el.checkVisibility() && getComputedStyle(el).display !== 'contents') return;
    const block = BLOCK.has(el.tagName);
    if (block) emit('\n');
    if (/^H[1-6]$/.test(el.tagName)) emit('#'.repeat(+el.tagName[1]) + ' ');
    if (el.tagName === 'TD' || el.tagName === 'TH') emit(' ');   // table cells stay apart
    if (el.matches(INTERACTIVE)) {
      const r = el.getBoundingClientRect();
      if (r.width >= 1 && r.height >= 1) {
        const i = els.length;
        els.push(el);
        meta.push({ i, tag: el.tagName.toLowerCase(), x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2),
          w: Math.round(r.width), h: Math.round(r.height),
          inView: r.bottom > 0 && r.top < H && r.right > 0 && r.left < W, at: len });
        const d = leaf(el) ? '' : drawn(el);
        emit(`[${i}${describe(el)}${d ? ` "${d}"` : ''}]`);
        if (leaf(el) || d) return;
      }
    } else {
      const d = drawn(el);
      if (d) { emit(`(${d})`); return; }
    }
    if (el.shadowRoot) for (const c of el.shadowRoot.childNodes) walk(c);
    for (const c of el.childNodes) walk(c);
    if (block) emit('\n');
  };
  const root = document.body || document.documentElement;   // null while a page swaps its document out
  if (root) walk(root);
  window.__pc = els;
  const text = out.join('');
  return { url: location.href, title: document.title, text, elements: meta,
    scroll: { y: Math.round(scrollY), height: Math.round(document.documentElement?.scrollHeight || 0), viewport: H } };
}
