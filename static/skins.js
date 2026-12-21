// Styles de l'application (Lévitation, Machine, Affiche). Chargé AVANT le script principal de index.html : ses variables
// (windows, tiles, apps, current…) ne sont donc lues qu'à l'appel, jamais au chargement.
// Ajouter un style : une entrée dans SKINS, une fonction dans HOME (l'accueil), et ses règles [data-skin="…"] dans skins.css.
window.Skin = (() => {
  const root = document.documentElement, el = id => document.getElementById(id);
  const SKINS = {
    levitation: { nom: 'Lévitation', txt: 'Tes fenêtres flottent', bar: '#0b2c35',
      svg: '<rect width="120" height="76" fill="#0b2c35"/><g transform="matrix(.866 .5 -.866 .5 60 36)"><rect width="38" height="30" rx="3" fill="#2b6470"/></g><g transform="matrix(.866 .5 -.866 .5 60 22)"><rect width="38" height="30" rx="3" fill="#f6d9cc"/></g><g transform="matrix(.866 .5 -.866 .5 60 8)"><rect width="38" height="30" rx="3" fill="#ff6a4d"/></g>' },
    machine: { nom: 'Machine', txt: 'Une télécommande', bar: '#dcddd8',
      svg: '<rect width="120" height="76" fill="#d5d6d1"/><rect x="10" y="10" width="46" height="56" rx="5" fill="#1d1f1e"/><rect x="14" y="14" width="38" height="48" rx="2" fill="#b7cfbd"/><circle cx="88" cy="32" r="20" fill="#272928"/><rect x="86" y="15" width="4" height="10" rx="2" fill="#f2541b"/><rect x="66" y="58" width="44" height="9" rx="3" fill="#f2541b"/>' },
    affiche: { nom: 'Affiche', txt: 'Des mots géants', bar: '#ffffff',
      svg: '<rect width="120" height="40" fill="#2438ff"/><rect y="40" width="120" height="20" fill="#ff4a36"/><rect y="60" width="120" height="16" fill="#ffc2d6"/><path d="M8 14h62v18H8z" fill="#fff"/><path d="M8 45h44v11H8zM8 63h32v9H8z" fill="#101014"/>' },
    classique: { nom: 'Classique', txt: 'Clair ou sombre',
      svg: '<rect width="120" height="76" fill="#f3f5fa"/><rect x="12" y="10" width="96" height="10" rx="5" fill="#2563eb"/><rect x="12" y="27" width="45" height="38" rx="6" fill="#fff" stroke="#d5dae3"/><rect x="63" y="27" width="45" height="38" rx="6" fill="#fff" stroke="#d5dae3"/>' },
  };
  let id = root.dataset.skin, sig = '', sel = null, turn = 0, sorting = false;   // sorting : pile en cours de réorganisation, on ne la redessine pas
  const on = () => id !== 'classique', still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const mk = (tag, cls, txt) => { const n = document.createElement(tag); if (cls) n.className = cls; if (txt !== undefined) n.textContent = txt; if (tag === 'button') n.type = 'button'; return n; };
  const add = (p, ...c) => { p.append(...c); return p; };
  const pic = w => { const d = mk('div', 'pic'); d.dataset.k = w.key; return d; };   // miniature : remplie par paint()
  const logo = w => { const a = mk('span', 'avatar', appName(w).charAt(0)); a.style.background = colorOf(w.process || 'x'); paintLogo(a, w.icon); return a; };
  const list = () => [...windows].sort((a, b) => !!a.minimized - !!b.minimized);   // le PC les donne de la plus proche à la plus lointaine ; les réduites à la fin
  const openApps = focus => { setHomeTab('apps'); scrollTo(0, 0); if (focus) el('search').focus(); };

  // ---- Accueils ----
  const HOME = {
    // Vue éclatée du PC : chaque fenêtre est une plaque en suspension, celle de devant en haut, l'écran du PC à la base
    levitation(h, L) {
      const stack = mk('div', 'stack'), floor = mk('div', 'floor'), dock = mk('section', 'dock');
      add(h, stack, dock); drawDock(dock);
      const s = Math.min(stack.clientWidth / 390, 1.35), sw = 170 * s, sh = 122 * s, x0 = 14 * s + .866 * sh, rx = x0 + .866 * sw, tall = (sw + sh) / 2 + 12 * s;
      const n = L.length, room = stack.clientHeight - tall - 26, gap = n ? Math.max(86, Math.min(118 * s, room / n)) : 0;
      const top = Math.max(10, (room - n * gap) / 2 + 10);
      add(stack, floor); floor.style.height = top + n * gap + tall + 84 + 'px';   // de la marge en bas : la dernière plaque peut défiler au-dessus de la loupe
      const disc = mk('div', 'disc'); disc.style.cssText = `left:${x0 - 1.15 * sw}px;width:${2.3 * sw}px;height:${.95 * sw}px;top:${top + n * gap + tall / 2 - .475 * sw}px`; floor.append(disc);
      const layer = (w, i) => {
        const y = top + i * gap, lay = mk('div', 'lay' + (w ? '' : ' base') + (w && w.minimized ? ' min' : '')), cy = y + sw / 2;
        lay.style.cssText = `left:${x0}px;top:${y}px;--d:${(n - i) * gap}px;--t:${(n - i) * 45}ms`;
        for (const d of [8, 4, 0]) {
          const p = mk('div', d ? 'edge' : 'face'); p.style.cssText = `width:${sw}px;height:${sh}px;top:${d * s}px`; lay.append(p);
          if (!d) {
            if (w) { p.append(w.minimized ? logo(w) : pic(w)); p.onclick = () => go(); }
            if (i) { const sd = mk('div', 'shade'); sd.style.transform = `translate(${-Math.min(gap / s - 74, 60)}px, ${-Math.min(gap / s - 74, 60)}px)`; p.append(sd); }
          }
        }
        const line = mk('i', 'line'); line.style.cssText = `left:${rx}px;top:${cy}px;width:${17 * s}px`;
        const lab = mk('button', 'lab' + (i === 0 && w ? ' front' : '')); lab.style.cssText = `left:${rx + 20 * s}px;top:${cy - 32}px`;
        const go = () => { if (!w) { refresh(true); return; } if (still()) { openWindow(w); return; } lay.classList.add('go'); setTimeout(() => openWindow(w), 170); };
        lab.onclick = go;
        if (w) add(lab, logo(w), mk('b', '', appName(w)), mk('small', '', w.minimized ? 'Réduite' : w.title));
        else add(lab, mk('b', '', 'Ton PC'), mk('small', '', n ? 'En ligne' : 'Aucune fenêtre'));
        if (!w) return [lay, line, lab];
        const x = closeButton(w), u = sw - 4 * s, v = 4 * s;   // point (u, v) de la plaque : centré sur son coin haut droit, donc à moitié dehors
        x.style.left = x0 + .866 * (u - v) - 14 + 'px'; x.style.top = y + .5 * (u + v) - 14 + 'px';   // suit sa plaque quand on la déplace
        return [lay, line, lab, x];
      };
      const groups = []; add(floor, ...layer(null, n)); for (let i = n - 1; i >= 0; i--) add(floor, ...(groups[i] = layer(L[i], i)));
      sortable(stack, floor, L, groups, gap);
    },

    // Télécommande : la molette fait défiler les fenêtres (un cran = une fenêtre, sans fin), l'écran montre celle qui est choisie
    machine(h, L) {
      if (!L.some(w => w.key === sel)) sel = L.length ? L[0].key : null;
      const im = mk('div', 'pic'), nm = mk('b'), ti = mk('span', 'ti'), ct = mk('span', 'ct'), st = mk('span');
      const lcd = add(mk('div', 'lcd'), add(mk('div', 'scr'), add(mk('div', 'top'), st, ct), im, nm, ti));
      const prev = mk('button', 'side l'), next = mk('button', 'side r'), knob = mk('div', 'knob');
      const pol = (a, r) => `${(150 + r * Math.cos(a * Math.PI / 180)).toFixed(1)} ${(150 + r * Math.sin(a * Math.PI / 180)).toFixed(1)}`;
      let ticks = '', grip = ''; for (let a = 0; a < 360; a += 10) ticks += `<path d="M${pol(a, 106)}L${pol(a, a % 30 ? 112 : 118)}" stroke-width="${a % 30 ? 1.3 : 2.6}"/>`;
      for (let a = 0; a < 360; a += 8) grip += `<path d="M${pol(a, 84)}L${pol(a, 92)}"/>`;
      knob.innerHTML = `<svg viewBox="24 24 258 258" aria-hidden="true"><defs><linearGradient id="kg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#4a4d4b"/><stop offset="1" stop-color="#1b1d1c"/></linearGradient></defs><g stroke="#1d1f1e">${ticks}</g><ellipse cx="156" cy="163" rx="94" ry="92" fill="#8f918b"/><circle cx="150" cy="150" r="93" fill="#272928"/><g class="rot"><g stroke="#0c0d0d" stroke-width="3">${grip}</g></g><circle cx="150" cy="150" r="78" fill="url(#kg)"/><circle cx="150" cy="150" r="77" fill="none" stroke="#6a6d6a" stroke-width="1.5"/><g class="rot"><rect x="145" y="78" width="10" height="38" rx="5" fill="#f2541b"/></g></svg>`;
      knob.tabIndex = 0; knob.setAttribute('role', 'slider'); knob.setAttribute('aria-label', 'Choisir une fenêtre'); knob.setAttribute('aria-valuemin', 1); knob.setAttribute('aria-valuemax', Math.max(1, L.length));
      const rots = knob.querySelectorAll('.rot'), spin = () => rots.forEach(r => { r.style.transform = `rotate(${turn}deg)`; });
      const at = () => Math.max(0, L.findIndex(w => w.key === sel)), mod = i => (i + L.length) % L.length;
      const draw = () => {
        const i = at(), w = L[i]; spin();
        st.textContent = el('pc').textContent.replace('●', '').trim(); ct.textContent = L.length ? `${i + 1}/${L.length}` : '0/0';
        nm.textContent = w ? appName(w) : 'Aucune fenêtre'; ti.textContent = w ? (w.minimized ? 'Réduite : ' : '') + w.title : 'Ouvre une appli';
        nm.style.fontSize = Math.min(38, nm.clientWidth / (Math.max(...nm.textContent.split(/\s+/).map(x => x.length)) * .405), nm.clientHeight / (nm.textContent.split(/\s+/).length * .87)).toFixed(1) + 'px';   // VT323 : chasse fixe de 0,4 em
        im.dataset.k = w ? w.key : ''; im.style.backgroundImage = ''; const t = w && tiles.get(w.key); if (t && t.url && !w.minimized) paint(w.key, t.url);
        prev.textContent = L.length > 1 ? appName(L[mod(i - 1)]) : ''; next.textContent = L.length > 2 ? appName(L[mod(i + 1)]) : '';
        knob.setAttribute('aria-valuenow', i + 1); knob.setAttribute('aria-valuetext', nm.textContent);
      };
      const step = d => { if (L.length < 2) return; sel = L[mod(at() + d)].key; buzz('tick'); draw(); };
      prev.onclick = () => { turn -= 30; step(-1); }; next.onclick = () => { turn += 30; step(1); };
      knob.onkeydown = e => { if (/Right|Up/.test(e.key)) next.onclick(); else if (/Left|Down/.test(e.key)) prev.onclick(); else if (e.key === 'Enter') take.click(); };
      let g = null;
      const ang = e => { const r = knob.getBoundingClientRect(); return Math.atan2(e.clientY - r.top - r.height / 2, e.clientX - r.left - r.width / 2) * 180 / Math.PI; };
      knob.onpointerdown = e => { knob.setPointerCapture(e.pointerId); g = { a: ang(e), acc: 0 }; knob.classList.add('held'); };
      knob.onpointermove = e => {
        if (!g) return; const a = ang(e); let d = a - g.a; if (d > 180) d -= 360; if (d < -180) d += 360;
        g.a = a; g.acc += d; turn += d; while (Math.abs(g.acc) >= 30) { const k = Math.sign(g.acc); g.acc -= 30 * k; step(k); } spin();
      };
      knob.onpointerup = knob.onpointercancel = () => { g = null; knob.classList.remove('held'); turn = Math.round(turn / 30) * 30; spin(); };
      const take = mk('button', 'take', 'Prendre la main'), ap = mk('button', 'k', 'Applis'), se = mk('button', 'k dark', 'Réglages');
      take.onclick = () => { const w = L[at()]; if (w) openWindow(w); else openApps(); }; ap.onclick = () => openApps(); se.onclick = () => goTab('settings');
      add(h, lcd, add(mk('div', 'dial'), prev, knob, next), add(mk('div', 'keysrow'), take, ap, se)); draw();
    },

    // Un bandeau plein par fenêtre, son nom aussi grand que l'écran le permet
    affiche(h, L) {
      const bands = mk('div', 'bands'), foot = mk('button', 'foot'); add(h, bands, foot);
      foot.innerHTML = 'Ouvrir une appli<svg aria-hidden="true" width="40" height="40" viewBox="0 0 44 44"><path d="M22 2v40M2 22h40" stroke="#ffc2d6" stroke-width="8"/></svg>'; foot.onclick = () => openApps();
      const nms = [];
      L.forEach((w, i) => {
        const b = mk('button', 'band c' + i % 4 + (i ? '' : ' first')), nm = mk('b', '', appName(w));
        add(b, add(mk('span', 'info'), mk('span', '', w.minimized ? 'Réduite' : i ? 'Ouverte' : 'Devant'), mk('span', 'ti', w.title)));
        if (!i && !w.minimized) b.append(pic(w)); b.append(nm); b.onclick = () => openWindow(w); bands.append(b); nms.push([b, nm, i]);
      });
      if (!L.length) bands.append(add(mk('div', 'band c0 first'), mk('b', 'none', 'Rien d\'ouvert')));
      const fit = () => nms.forEach(([b, nm, i]) => { nm.style.fontSize = '100px'; const z = Math.min(100 * (b.clientWidth - 34) / nm.scrollWidth, b.clientHeight * (i ? .7 : .42), 150); nm.style.fontSize = z.toFixed(1) + 'px'; });
      fit(); document.fonts.load('100px Anton').then(fit).catch(() => {});
    },
  };
  // Appui long sur une fenêtre, puis glisser : elle change de place dans la pile, et sur le PC. Les réduites restent en bas.
  function sortable(stack, floor, L, groups, gap) {
    const m = L.filter(w => !w.minimized).length; if (m < 2) return;
    let g = null, skip = false;
    const move = (i, y) => groups[i].forEach(e => { e.style.transform = y ? `translateY(${y}px)` : ''; });
    const place = () => {   // les autres fenêtres s'écartent
      const dy = g.y - g.sy + stack.scrollTop - g.s0, k = Math.min(m - 1, Math.max(0, Math.round(g.i + dy / gap)));
      move(g.i, Math.min((m - 1 - g.i) * gap + 20, Math.max(-g.i * gap - 20, dy)));
      if (k === g.k) return; g.k = k; buzz('tick');
      groups.forEach((els, j) => {
        const slot = j === g.i ? k : j > g.i && j <= k ? j - 1 : j < g.i && j >= k ? j + 1 : j;
        els.forEach(e => { e.style.zIndex = L.length - slot; }); if (j !== g.i) move(j, (slot - j) * gap);
      });
    };
    const scroll = () => {   // près d'un bord, la pile défile toute seule
      if (!g || !g.up) return; const r = stack.getBoundingClientRect(), v = g.y < r.top + 56 ? -6 : g.y > r.bottom - 56 ? 6 : 0;
      if (v) { stack.scrollTop += v; place(); } requestAnimationFrame(scroll);
    };
    const lift = () => {
      if (!g || !stack.isConnected) return; g.up = skip = sorting = true; g.s0 = stack.scrollTop; g.sy = g.y;
      try { stack.setPointerCapture(g.id); } catch (e) {}
      h.classList.remove('enter'); floor.classList.add('sorting'); groups[g.i].forEach(e => e.classList.add('lift'));
      buzz('heavy'); place(); requestAnimationFrame(scroll); localStorage.setItem('rd_sorted', '1'); el('toast').style.display = 'none';
    };
    const h = el('skinHome');
    const drop = async keep => {
      if (!g) return; clearTimeout(g.timer); const { i, k, up } = g; g = null; if (!up) return;
      groups[i].forEach(e => e.classList.remove('lift'));
      if (!keep || k === i) { groups.forEach((els, j) => { move(j, 0); els.forEach(e => { e.style.zIndex = ''; }); }); floor.classList.remove('sorting'); sorting = false; return; }
      move(i, (k - i) * gap); buzz('click');
      const order = L.slice(0, m); order.splice(k, 0, order.splice(i, 1)[0]);
      try { await api('/api/windows/order', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ hwnds: order.filter(w => w.hwnd).map(w => w.hwnd) }) }); }
      catch (e) { toast('Ordre non changé : ' + e.message); }
      sorting = false; sig = ''; refresh(false);
    };
    for (let i = 0; i < m; i++) for (const t of [groups[i][0], groups[i][2]]) t.addEventListener('pointerdown', e => {
      if (g || sorting || e.button) return; g = { id: e.pointerId, i, k: -1, x: e.clientX, sy: e.clientY, y: e.clientY, s0: 0, up: false, timer: setTimeout(lift, 300) };
    });
    stack.addEventListener('pointerdown', () => { skip = false; }, true);
    stack.addEventListener('pointermove', e => {
      if (!g || e.pointerId !== g.id) return; if (g.up) { g.y = e.clientY; place(); return; }
      if (Math.hypot(e.clientX - g.x, e.clientY - g.sy) > 9) { clearTimeout(g.timer); g = null; } else g.y = e.clientY;
    });
    stack.addEventListener('pointerup', e => { if (g && e.pointerId === g.id) drop(true); });
    stack.addEventListener('pointercancel', e => { if (g && e.pointerId === g.id) drop(false); });
    stack.addEventListener('touchmove', e => { if (g && g.up) e.preventDefault(); }, { passive: false });   // sinon le doigt ferait défiler la pile
    stack.addEventListener('click', e => { if (skip) { e.stopPropagation(); e.preventDefault(); } }, true);   // lâcher n'ouvre pas la fenêtre
    stack.addEventListener('contextmenu', e => e.preventDefault());
    if (!localStorage.getItem('rd_sorted')) { localStorage.setItem('rd_sorted', '0'); toast('Astuce : reste appuyé sur une fenêtre pour la changer de place', 5000); }
  }
  function drawDock(d) {   // Lévitation : une simple loupe pour chercher et lancer une application
    if (!d) return; d.textContent = '';
    const find = mk('button', 'find'); find.setAttribute('aria-label', 'Rechercher une application'); find.onclick = () => openApps(true);
    find.innerHTML = '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="6"/><path d="M16 16l4 4"/></svg>';
    d.append(find);
  }

  function paint(key, url) {
    if (!on()) return; const img = new Image();
    img.onload = () => el('skinHome').querySelectorAll(`.pic[data-k="${key}"]`).forEach(p => { p.style.backgroundImage = `url(${url})`; });
    img.src = url;
  }
  function render(force) {
    const h = el('skinHome'); if (sorting || !on() || !el('home').classList.contains('on') || homeTab !== 'run') return;
    const L = list(), s = [id, innerWidth, innerHeight, ...L.map(w => [w.key, w.title, w.minimized].join())].join('|');
    if (s === sig && !force) return;
    const old = h.querySelector('.stack, .bands'), y = old ? old.scrollTop : 0;
    sig = s; h.textContent = ''; h.classList.toggle('enter', !!force); HOME[id](h, L);
    const now = h.querySelector('.stack, .bands'); if (now) now.scrollTop = y;
    for (const w of L) { const t = tiles.get(w.key); if (t && t.url && !w.minimized) paint(w.key, t.url); }
  }
  addEventListener('resize', () => render(false));

  // ---- Menu de la bulle ----
  // Lévitation : la bulle se colle au bord le plus proche et les actions s'ouvrent en arc vers le centre de l'écran
  const R = 166, roomy = () => innerHeight >= 2 * R + 210 && innerWidth >= 330;
  function fabAt(pos) {
    if (id !== 'levitation' || !roomy()) return null;
    const left = pos.fx < .5;
    return { left, x: left ? 22 : innerWidth - 52 - 22, y: Math.min(Math.max(pos.fy * (innerHeight - 52), R + 95), innerHeight - R - 52 - 62) };
  }
  function placeMenu(f) {
    const m = el('fsMenu'); if (!on()) return false;
    m.classList.toggle('flat', id === 'levitation' && !roomy()); m.style.left = m.style.top = '';
    // Sept actions au plus sur le grand arc (au-delà les ronds recouvrent les libellés) ; Bureau et Réglages vont sur un petit arc intérieur
    const b = [...m.querySelectorAll('button:not(#fsClose):not(#fsDesk):not(#fsPc)')];
    ['fsDesk', 'fsPc'].forEach((name, i) => {
      const n = el(name);
      if (id !== 'levitation' || !roomy()) { n.style.left = n.style.top = ''; return; }
      const dx = (f.left ? 1 : -1) * 78, dy = i ? 50 : -50;
      n.style.left = f.x + 26 + dx - 38 + 'px'; n.style.top = f.y + 26 + dy - 29 + 'px';
      n.style.setProperty('--fx', -dx + 'px'); n.style.setProperty('--fy', -dy + 'px');
    });
    b.forEach((n, i) => {
      if (id !== 'levitation' || !roomy()) { n.style.left = n.style.top = ''; return; }
      const a = (90 + (f.left ? -1 : 1) * 180 * i / (b.length - 1)) * Math.PI / 180;
      n.style.left = f.x + 26 + R * Math.cos(a) - 38 + 'px'; n.style.top = f.y + 26 - R * Math.sin(a) - 29 + 'px';
      n.style.setProperty('--fx', -R * Math.cos(a) + 'px'); n.style.setProperty('--fy', R * Math.sin(a) + 'px');
    });
    return true;
  }
  function head() {
    if (!on() || !current) return; const a = appName(current), st = current.size ? SIZE_LABEL[current.size] : 'Taille d\'origine';
    const [b, sp] = el('menuHead').children; b.textContent = a; sp.textContent = current.title;
    const [l, r] = el('deckLcd').children; l.textContent = a; r.textContent = st;
    el('fsTabs').querySelector('.st').textContent = windows.length || '';
  }
  // Après ces actions, on veut voir l'écran du PC : le menu se referme
  el('fsMenu').addEventListener('click', e => { const b = e.target.closest('button'); if (on() && b && ['fsPad', 'fsKeys'].includes(b.id)) toggleMenu(false); });

  // ---- Choix du style (Paramètres) ----
  function set(k) {
    if (!SKINS[k]) return; id = k; root.dataset.skin = k; if (on()) root.dataset.sk = ''; else delete root.dataset.sk;
    localStorage.setItem('rd_skin', k); sig = ''; el('skinHome').textContent = ''; const m = el('fsMenu'); m.classList.remove('flat'); m.querySelectorAll('button').forEach(b => { b.style.left = b.style.top = ''; });
    setTheme(root.dataset.theme); pick();
  }
  function pick() {
    const p = el('skinPick'); p.textContent = '';
    for (const [k, s] of Object.entries(SKINS)) { const b = mk('button', k === id ? 'on' : ''); b.setAttribute('aria-pressed', k === id); b.innerHTML = `<svg viewBox="0 0 120 76" aria-hidden="true">${s.svg}</svg>`; add(b, mk('b', '', s.nom), mk('small', '', s.txt)); b.onclick = () => set(k); p.append(b); }
  }
  pick();
  return { on, set, render, paint, head, fabAt, placeMenu, bar: () => SKINS[id].bar, apps: () => { if (id === 'levitation') drawDock(el('skinHome').querySelector('.dock')); },
    wait: () => { const h = el('skinHome'); if (on() && !h.firstChild) h.append(mk('p', 'wait', 'Connexion au PC…')); } };
})();
