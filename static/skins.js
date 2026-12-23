// Styles de l'application (Lévitation, Machine, Affiche, Immersion, Volets, Horizon). Chargé AVANT le script principal de index.html : ses variables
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
    immersion: { nom: 'Immersion', txt: 'La fenêtre colore tout', bar: '#17131f',
      svg: '<defs><linearGradient id="pkI" x2="1" y2="1"><stop stop-color="#6b2a7a"/><stop offset="1" stop-color="#c2452f"/></linearGradient></defs><rect width="120" height="76" fill="url(#pkI)"/><rect x="2" y="14" width="22" height="38" rx="5" fill="#fff" opacity=".28"/><rect x="96" y="14" width="22" height="38" rx="5" fill="#fff" opacity=".28"/><rect x="31" y="8" width="58" height="48" rx="8" fill="#ffc98a"/><path d="M31 40c18-14 34 4 58-9v17a8 8 0 0 1-8 8H39a8 8 0 0 1-8-8z" fill="#b83c3c"/><rect x="34" y="62" width="52" height="9" rx="4.5" fill="#fff" opacity=".5"/>' },
    volets: { nom: 'Volets', txt: 'Une tranche par fenêtre', bar: '#ffffff',
      svg: '<rect width="120" height="76" fill="#fff"/><rect x="6" y="6" width="15" height="64" rx="4" fill="#c91f5f"/><rect x="24" y="6" width="48" height="64" rx="4" fill="#0c6ea8"/><rect x="24" y="6" width="48" height="34" rx="4" fill="#9be0ee"/><rect x="75" y="6" width="15" height="64" rx="4" fill="#1f7a56"/><rect x="93" y="6" width="21" height="64" rx="4" fill="#ffd400"/>' },
    horizon: { nom: 'Horizon', txt: 'La mer et le soleil', bar: '#427acd',
      svg: '<defs><linearGradient id="pkH" x2="0" y2="1"><stop stop-color="#427acd"/><stop offset="1" stop-color="#ffc08c"/></linearGradient></defs><rect width="120" height="48" fill="url(#pkH)"/><circle cx="92" cy="32" r="11" fill="#fff6df"/><rect y="44" width="120" height="32" fill="#2f5c9c"/><rect x="36" y="14" width="40" height="22" rx="3" fill="#fff" opacity=".6"/><rect x="28" y="24" width="56" height="34" rx="4" fill="#fff"/><path d="M84 66h22M90 56h16" stroke="#ffe9c0" stroke-width="2.5" stroke-linecap="round"/>' },
  };
  let id = root.dataset.skin, sig = '', sel = null, turn = 0, sorting = false;   // sorting : pile en cours de réorganisation, on ne la redessine pas
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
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

    // La fenêtre choisie prend presque toute la place et ses couleurs remplissent l'écran : on glisse de côté
    immersion(h, L) {
      glide(h, L, { cap: true, dots: true, hint: 'Glisse de côté pour changer de fenêtre, reste appuyé pour la déplacer',
        make(w) { const e = mk('div', 'fen'); return add(e, blank(w), pic(w), closeButton(w)); },
        q: (dx, dy, box) => -dx / (box.clientWidth * .72),
        place(F, p, box) {
          const W = box.clientWidth, H = box.clientHeight, cw = Math.min(W * .78, H * 1.5), light = el('ambi');
          F.forEach((f, i) => {
            const d = i - p, a = Math.abs(d), ch = Math.round(lim(f.ar ? cw / f.ar * 2.2 : H * .8, H * .74, H)), z = cw + 'x' + ch;   // une fenêtre large est recadrée, le centre reste visible
            if (f.z !== z) { f.z = z; f.e.style.cssText += `;width:${cw}px;height:${ch}px;margin:${-ch / 2}px 0 0 ${-cw / 2}px`; }
            f.e.style.transform = `perspective(900px) translateX(${d * cw * 1.05}px) rotateY(${lim(d * -16, -30, 30)}deg) scale(${1 - Math.min(a, 2) * .09})`;
            f.e.style.visibility = a > 2 ? 'hidden' : ''; f.e.style.zIndex = 50 - Math.round(a * 4);
            if (!f.l) { f.l = mk('canvas'); light.append(f.l); glow(f); }
            f.l.style.opacity = lim(1 - a, 0, 1); f.l.style.display = a >= 1 ? 'none' : '';
          });
        } });
    },

    // Une tranche de couleur par fenêtre : elle s'ouvre sous le doigt
    volets(h, L) {
      const at = (e, box, n) => { const r = box.getBoundingClientRect(); return (e.clientX - r.left) / r.width * n - .5; };
      glide(h, L, { hint: 'Passe le doigt sur les tranches, reste appuyé pour en déplacer une', at,
        make(w) { const e = mk('div', 'fen'); return add(e, blank(w), pic(w), mk('span', 'nm'), add(mk('div', 'leg'), mk('b'), mk('small')), closeButton(w)); },
        place(F, p, box) {
          const W = box.clientWidth, H = box.clientHeight, n = F.length, G = 6, open = n > 1 ? Math.round(W * (n > 2 ? .585 : .72)) : W;
          const shut = n > 1 ? Math.max(28, (W - open - G * (n - 1)) / (n - 1)) : 0, all = open + (n - 1) * (shut + G);
          let x = (W - all) * (n > 1 ? lim(p, 0, n - 1) / (n - 1) : 0);   // beaucoup de fenêtres : la rangée défile avec le doigt
          F.forEach((f, i) => {
            const k = lim(1 - Math.abs(i - p), 0, 1), w = shut + (open - shut) * k, ph = Math.round(lim(f.ar ? open / f.ar * 2 : H * .5, H * .3, H * .66)), z = open + 'x' + ph;
            if (f.z !== z) { f.z = z; for (const c of f.e.querySelectorAll('.pic, .blank')) c.style.cssText += `;width:${open}px;height:${ph}px`; f.e.querySelector('.leg').style.width = open + 'px'; f.e.querySelector('.leg b').style.fontSize = Math.min(30, (open - 36) / (Math.max(...appName(f.w).split(/[\s-]+/).map(t => t.length)) * .6)) + 'px'; }   // un mot long rétrécit au lieu d'être coupé
            f.e.style.width = w + 'px'; f.e.style.transform = `translateX(${x}px)`; f.e.style.setProperty('--k', k.toFixed(3)); x += w + G;
          });
        } });
    },

    // Les fenêtres viennent du large, le ciel suit la luminosité du PC : on tire vers soi pour voir la suivante
    horizon(h, L) {
      glide(h, L, { cap: true, hint: 'Tire une fenêtre vers toi pour voir la suivante, reste appuyé pour la déplacer',
        make(w) { const e = mk('div', 'fen'); return add(e, add(mk('div', 'barre'), logo(w), mk('b')), add(mk('div', 'corps'), blank(w), pic(w)), mk('div', 'brume'), closeButton(w)); },
        q: (dx, dy) => dy / 190,
        place(F, p, box) {
          const W = box.clientWidth, H = box.clientHeight, cw = Math.min(W - 40, 330, H * .95), ch = Math.round(cw * .7), k = Math.min(1, H / 480), hor = Math.min(H * .66, H - ch / 2 - 22 * k), y0 = hor + 8 - ch / 2;
          Sea.line = box.getBoundingClientRect().top + hor; const c = Sea.tone()[1];
          F.forEach((f, i) => {
            const d = i - p, near = d < 0, s = near ? 1 - d * .22 : 1 / (1 + .34 * d), z = cw + 'x' + ch;
            if (f.z !== z) { f.z = z; f.e.style.cssText += `;width:${cw}px;height:${ch}px;margin-left:${-cw / 2}px`; }
            f.e.style.transform = `translateY(${y0 + (near ? -d * 330 : -128 * k * d * s)}px) scale(${s})`; f.e.style.opacity = near ? lim(1 + d * 1.6, 0, 1) : lim(5 - d, 0, 1);
            f.e.style.visibility = d > 5 || d < -.7 ? 'hidden' : ''; f.e.style.zIndex = 90 - i; f.e.lastChild.previousSibling.style.background = `rgba(${c},${lim(d * .17, 0, .6)})`;
          });
        } });
    },
  };

  // ---- Commun à Immersion, Volets et Horizon : les fenêtres suivent le doigt, puis s'arrêtent sur la plus proche ----
  let live = null, spot = 0;
  const lim = (v, a, b) => Math.max(a, Math.min(b, v));
  const GLIDE = ['immersion', 'volets', 'horizon'];
  const svg = d => `<svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
  const DOCK = [['Bureau', '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', () => openDesktop()],
    ['Applis', '<rect x="4" y="4" width="6.5" height="6.5" rx="2"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="2"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="2"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="2"/>', () => openApps()],
    ['Son', '<path d="M4 9v6h4l5 4V5L8 9zM17 9a4 4 0 0 1 0 6"/>', () => openPc()],
    ['Réglages', '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>', () => goTab('settings')]];
  const blank = w => add(mk('div', 'blank'), logo(w));   // sous la miniature : visible tant qu'elle n'est pas arrivée, ou si la fenêtre est réduite
  function glide(h, L, o) {
    const box = mk('div', 'show'), cap = o.cap && add(mk('div', 'cap'), mk('h2'), mk('p')), dots = o.dots && mk('div', 'dots'), dock = mk('nav', 'dockbar');
    for (const [n, d, go] of DOCK) { const b = mk('button'); b.innerHTML = svg(d); b.append(mk('span', '', n)); b.onclick = go; dock.append(b); }
    el('ambi').textContent = '';
    const F = L.map(w => ({ w, e: o.make(w), ar: (tiles.get(w.key) || {}).ar })), last = F.length - 1, m = L.filter(w => !w.minimized).length;
    for (const f of F) { f.e.setAttribute('role', 'button'); f.e.tabIndex = 0; f.e.classList.toggle('min', !!f.w.minimized); box.append(f.e); hue(f.w, c => { f.c = c; f.e.style.setProperty('--c', c); if (f.l) glow(f); }); if (dots) dots.append(mk('i')); }
    if (!F.length && !cap) box.append(add(mk('div', 'rien'), mk('b', '', 'Rien d\'ouvert'), mk('small', '', 'Lance une application')));
    add(h, box); if (cap) h.append(cap); if (dots) h.append(dots); h.append(dock);
    let p = F.findIndex(f => f.w.key === sel), cur = -1, g = null, raf = 0, skip = false, soon = 0; if (p < 0) p = lim(spot, 0, Math.max(0, last));
    const text = f => {
      const n = appName(f.w), t = f.w.minimized ? 'Réduite' : f.w.title, put = (q, v) => { const x = f.e.querySelector(q); if (x && x.textContent !== v) x.textContent = v; };
      f.e.setAttribute('aria-label', n + ', ' + t); put('.nm', n); put('.leg b', n); put('.leg small', t); put('.barre b', n);
    };
    const say = () => { if (!cap) return; const w = F.length && F[cur < 0 ? 0 : cur].w; cap.firstChild.textContent = w ? appName(w) : 'Rien d\'ouvert'; cap.lastChild.textContent = w ? (w.minimized ? 'Réduite' : w.title) : 'Lance une application'; };
    const sharp = () => { const f = F[cur], t = f && tiles.get(f.w.key); if (t && !f.w.minimized && !t.big && box.isConnected) queueThumb(f.w, t); };   // la fenêtre choisie mérite une image plus nette
    const put = () => {
      if (!F.length) { say(); return; }
      o.place(F, p, box); const r = lim(Math.round(p), 0, last);
      if (cap) cap.style.opacity = 1 - lim(Math.abs(p - r) * 2.4, 0, 1);
      if (r === cur && sel === F[r].w.key) return;
      if (cur >= 0 && g && !g.up) buzz('tick'); cur = spot = r; sel = F[r].w.key; F.forEach((f, i) => f.e.classList.toggle('on', i === r));
      if (dots) [...dots.children].forEach((d, i) => d.classList.toggle('on', i === r)); say(); clearTimeout(soon); soon = setTimeout(sharp, 220);
    };
    const to = b => {   // rejoint une fenêtre en douceur, à la même vitesse quel que soit le rafraîchissement de l'écran
      cancelAnimationFrame(raf); b = lim(b, 0, Math.max(0, last)); if (still()) { p = b; put(); return; }
      let t0 = 0; const f = t => { const k = t0 ? 1 - Math.exp(-(t - t0) / 75) : .2; t0 = t; p += (b - p) * k; if (Math.abs(b - p) < .002) p = b; else raf = requestAnimationFrame(f); put(); }; raf = requestAnimationFrame(f);
    };
    const enter = f => { if (still() || f.w.minimized) { openWindow(f.w); return; } grow(f.e.querySelector('.pic'), f.c); setTimeout(() => openWindow(f.w), 190); };
    const lift = () => {
      if (!g || !box.isConnected) return; cancelAnimationFrame(raf); g.up = sorting = true; g.k = g.i; g.was = F.slice(); g.x = g.cx; g.y = g.cy; try { box.setPointerCapture(g.id); } catch (e) {}
      box.classList.add('sorting'); F[g.i].e.classList.add('lift'); p = g.i; buzz('heavy'); put(); localStorage.setItem('rd_sorted', '1'); el('toast').style.display = 'none';
    };
    const drop = keep => {
      const { i, k, was } = g; g = null; sorting = false; skip = true; setTimeout(() => { skip = false; box.classList.remove('sorting'); }, 260); F.forEach(f => f.e.classList.remove('lift'));
      if (!keep) { F.splice(0, F.length, ...was); p = i; put(); } else if (k !== i) { buzz('click'); saveOrder(F.slice(0, m).map(f => f.w)); }
    };
    box.addEventListener('pointerdown', e => {
      if (g || e.button || !F.length || e.target.closest('.winX')) return; cancelAnimationFrame(raf); const i = F.findIndex(f => f.e.contains(e.target));
      g = { id: e.pointerId, x: e.clientX, y: e.clientY, cx: e.clientX, cy: e.clientY, p, i, v: 0, q: 0, t: e.timeStamp };
      if (i >= 0 && i < m && m > 1) g.timer = setTimeout(lift, 380);
    });
    box.addEventListener('pointermove', e => {
      if (!g || e.pointerId !== g.id) return; g.cx = e.clientX; g.cy = e.clientY; const dx = e.clientX - g.x, dy = e.clientY - g.y;
      if (g.up) {
        const k = lim(Math.round(o.at ? o.at(e, box, F.length) : g.i - o.q(dx, dy, box) * 1.8), 0, m - 1); if (k === g.k) return;
        F.splice(k, 0, F.splice(g.k, 1)[0]); g.k = p = k; buzz('tick'); put(); return;
      }
      if (!g.b) { if (Math.hypot(dx, dy) < 8) return; clearTimeout(g.timer); g.b = true; g.x = e.clientX; g.y = e.clientY; g.t = e.timeStamp; try { box.setPointerCapture(e.pointerId); } catch (x) {} if (o.at) to(o.at(e, box, F.length)); return; }
      if (o.at) { to(o.at(e, box, F.length)); return; }
      const q = o.q(dx, dy, box); g.v = (q - g.q) / Math.max(1, e.timeStamp - g.t); g.q = q; g.t = e.timeStamp; p = lim(g.p + q, -.25, last + .25); put();
    });
    const end = (e, ok) => {
      if (!g || e.pointerId !== g.id) return; clearTimeout(g.timer); if (g.up) { drop(ok); return; }
      const a = g; g = null; if (!a.b) { if (p !== Math.round(p)) to(Math.round(p)); return; }
      to(o.at ? Math.round(lim(o.at(e, box, F.length), 0, last)) : lim(Math.round(p + a.v * 170), Math.round(p) - 1, Math.round(p) + 1));
    };
    box.addEventListener('pointerup', e => end(e, true)); box.addEventListener('pointercancel', e => end(e, false));
    box.addEventListener('contextmenu', e => e.preventDefault());
    box.addEventListener('click', e => { const i = F.findIndex(f => f.e.contains(e.target)); if (skip || i < 0) return; if (i === cur) enter(F[i]); else to(i); });
    box.addEventListener('keydown', e => { const s = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]; if (s) { e.preventDefault(); to(cur + s); } else if (e.key === 'Enter' && cur >= 0 && e.target.classList.contains('fen')) enter(F[cur]); });
    let roll = 0; box.addEventListener('wheel', e => { if (Date.now() - roll < 240) return; roll = Date.now(); to(cur + Math.sign(e.deltaY || e.deltaX)); }, { passive: true });
    F.forEach(text); new ResizeObserver(() => { if (box.isConnected) put(); }).observe(box); put();
    live = { id, box, put, busy: () => !!g, same: N => N.length === F.length && N.every((w, i) => w.key === F[i].w.key && !!w.minimized === !!F[i].w.minimized),
      update: N => { F.forEach((f, i) => { f.w = N[i]; text(f); }); say(); },
      photo: (k, img) => { const f = F.find(x => x.w.key === k); if (!f) return; f.img = img; const ar = img.naturalWidth / img.naturalHeight; if (Math.abs(ar - (f.ar || 0)) > .01) { f.ar = ar; put(); } if (f.l) glow(f); } };
    if (F.length > 1 && !localStorage.getItem('rd_hint_' + id)) { localStorage.setItem('rd_hint_' + id, '1'); toast(o.hint, 5000); }
  }
  function grow(from, c) {   // la fenêtre part de sa place et remplit l'écran pendant que la vraie image arrive
    const r = from.getBoundingClientRect(), d = mk('div', 'grow'); d.style.cssText = `left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;background-color:${c || '#111'};background-image:${from.style.backgroundImage || 'none'}`;
    document.body.append(d); d.offsetWidth; d.classList.add('go'); setTimeout(() => { d.style.opacity = 0; }, 430); setTimeout(() => d.remove(), 700);
  }

  // Couleur d'une application, tirée de son logo (assez sombre pour porter du texte blanc)
  const hues = new Map();
  function hue(w, cb) {
    const k = w.icon || w.process || 'x', got = hues.get(k); if (got) { cb(got); return; }
    const n = [...(w.process || 'x')].reduce((a, c) => (a * 31 + c.charCodeAt(0)) % 360, 0); cb(`hsl(${n} 58% 36%)`); if (!w.icon) return;
    loadIcon(w.icon, url => { const img = new Image(); img.onload = () => {
      const c = mk('canvas').getContext('2d', { willReadFrequently: true }); c.canvas.width = c.canvas.height = 24; c.drawImage(img, 0, 0, 24, 24); const d = c.getImageData(0, 0, 24, 24).data, bins = new Float32Array(24); let sum = 0, px = 0;
      for (let i = 0; i < d.length; i += 4) { if (d[i + 3] < 128) continue; px++; const [a, s] = hs(d[i], d[i + 1], d[i + 2]); if (s > .25) { bins[Math.floor(a / 15) % 24] += s; sum += s; } }
      const b = bins.indexOf(Math.max(...bins)), a = b * 15 + 7, v = sum < px * .08 ? 'hsl(215 16% 34%)' : `hsl(${a} 68% ${a > 40 && a < 200 ? 29 : 40}%)`; hues.set(k, v); cb(v);
    }; img.src = url; });
  }
  function hs(r, g, b) { const x = Math.max(r, g, b), n = Math.min(r, g, b), d = x - n; if (!d) return [0, 0]; const h = x === r ? (g - b) / d + 6 : x === g ? (b - r) / d + 2 : (r - g) / d + 4; return [h * 60 % 360, d / x]; }

  // Immersion : la miniature, réduite à presque rien puis floutée, éclaire tout l'écran. Dessinée une fois par image : rien à calculer pendant les gestes
  const ambi = mk('div'); ambi.id = 'ambi'; document.body.append(ambi);
  function glow(f) {
    const W = 48, H = 96, cv = f.l, c = cv.getContext('2d', { willReadFrequently: true }); cv.width = W; cv.height = H; c.fillStyle = f.c || '#33264a'; c.fillRect(0, 0, W, H);
    if (!f.img || f.w.minimized) { const g = c.createLinearGradient(0, 0, 0, H); g.addColorStop(0, 'rgba(0,0,0,.1)'); g.addColorStop(1, 'rgba(0,0,0,.6)'); c.fillStyle = g; c.fillRect(0, 0, W, H); return; }
    const k = Math.max((W + 24) / f.img.naturalWidth, (H + 24) / f.img.naturalHeight), w = f.img.naturalWidth * k, h = f.img.naturalHeight * k;
    c.filter = 'blur(5px) saturate(1.5)'; c.drawImage(f.img, (W - w) / 2, -12, w, h); c.filter = 'none';
    const d = c.getImageData(0, 0, W, H).data; let l = 0, s = 0; for (let i = 0; i < d.length; i += 4) { l += (d[i] * .3 + d[i + 1] * .59 + d[i + 2] * .11) / 255; s += hs(d[i], d[i + 1], d[i + 2])[1]; } l /= W * H; s /= W * H;
    if (s < .3) { c.globalAlpha = .9 * (1 - s / .3); c.globalCompositeOperation = 'color'; c.fillStyle = f.c; c.fillRect(0, 0, W, H); c.globalAlpha *= .72; c.globalCompositeOperation = 'source-over'; c.fillRect(0, 0, W, H); c.globalAlpha = 1; }   // page blanche ou grise : la couleur de l'application prend le relais
    if (l > .3) { c.fillStyle = `rgba(0,0,0,${1 - .3 / l})`; c.fillRect(0, 0, W, H); }   // le texte blanc reste lisible
  }

  // Horizon : le soleil est la luminosité du PC, le niveau de la mer est son volume
  const Sea = (() => {
    const cv = mk('canvas'), x = cv.getContext('2d'); cv.id = 'sea'; document.body.append(cv);
    const TON = [[0, [8, 16, 48], [34, 52, 110], [14, 28, 70]], [.3, [36, 40, 110], [232, 110, 104], [58, 44, 104]], [.6, [66, 122, 205], [255, 192, 140], [52, 92, 158]], [1, [42, 142, 232], [206, 236, 253], [24, 112, 182]]];
    const S = { line: 0 }; let raf = 0, last = 0, hy = .5, sx = .78, grab = null;
    const lum = () => el('pcLum').disabled || !el('pcLumVal').textContent ? 62 : +el('pcLum').value, vol = () => el('pcVol').disabled ? 50 : +el('pcVol').value;
    const deep = v => .62 - .32 * v / 100, sun = (v, h) => h + .05 - (h - .05) * v / 100;
    S.tone = () => { const l = lum() / 100; let i = 0; while (i < TON.length - 2 && l > TON[i + 1][0]) i++; const a = TON[i], b = TON[i + 1], k = (l - a[0]) / (b[0] - a[0]); return [1, 2, 3].map(n => a[n].map((v, j) => Math.round(v + (b[n][j] - v) * k))); };
    const mode = () => id !== 'horizon' || document.hidden ? '' : el('pcSheet').classList.contains('open') ? (innerHeight > 520 ? 'son' : '') : el('lock').classList.contains('on') ? 'lock' : el('home').classList.contains('on') && !document.body.classList.contains('appsTab') ? 'home' : '';
    function draw(t, md) {
      const w = innerWidth, h = innerHeight, q = Math.min(devicePixelRatio || 1, 1.75), son = md === 'son', V = vol(), L = lum(), l = L / 100;
      if (cv.width !== Math.round(w * q) || cv.height !== Math.round(h * q)) { cv.width = Math.round(w * q); cv.height = Math.round(h * q); } x.setTransform(q, 0, 0, q, 0, 0);
      const goal = son ? deep(V) : md === 'lock' ? .8 : S.line ? S.line / h : .5, soft = still() ? 1 : .16; hy += (goal - hy) * soft; sx += ((son ? .72 : .78) - sx) * soft;
      const y0 = hy * h, ys = (son ? sun(L, hy) : hy + .03 - (hy - .1) * l) * h, [c0, c1, c2] = S.tone(), R = c => `rgb(${c})`, X = sx * w;
      let g = x.createLinearGradient(0, 0, 0, y0); g.addColorStop(0, R(c0)); g.addColorStop(1, R(c1)); x.fillStyle = g; x.fillRect(0, 0, w, y0 + 2);
      if (l < .4) { x.fillStyle = '#fff'; for (let i = 0; i < 60; i++) { x.globalAlpha = (1 - l / .4) * (.35 + .6 * Math.abs(Math.sin(i * 7 + t / 1400))); x.fillRect((i * 97.3) % w, (i * i * 31.7) % (y0 * .86), 1.8, 1.8); } x.globalAlpha = 1; }
      g = x.createRadialGradient(X, ys, 10, X, ys, 190); g.addColorStop(0, 'rgba(255,238,200,.85)'); g.addColorStop(.25, 'rgba(255,214,160,.35)'); g.addColorStop(1, 'rgba(255,214,160,0)'); x.fillStyle = g; x.fillRect(0, 0, w, y0);
      x.fillStyle = l < .12 ? '#f2f4ff' : '#fff6df'; x.beginPath(); x.arc(X, ys, son ? 44 : 34, 0, 7); x.fill();
      g = x.createLinearGradient(0, y0, 0, h); g.addColorStop(0, R(c1.map((v, i) => Math.round(v * .62 + c2[i] * .38)))); g.addColorStop(.28, R(c2)); g.addColorStop(1, R(c2.map(v => Math.round(v * .5)))); x.fillStyle = g; x.fillRect(0, y0, w, h - y0);
      const amp = son ? .4 + V / 38 : 1.3; x.lineCap = 'round';
      for (let k = 1; k < 17; k++) {
        const u = k / 16, y = y0 + (h - y0) * Math.pow(u, 1.75), a = amp * (.4 + u * 3.4); x.strokeStyle = `rgba(255,255,255,${.05 + .11 * (1 - u)})`; x.lineWidth = 1 + u * 1.6; x.beginPath();
        for (let i = 0; i <= w; i += 12) { const z = y + Math.sin(i * (.05 - .032 * u) + t / 900 * (1 + k % 3 * .35) + k * 1.9) * a; i ? x.lineTo(i, z) : x.moveTo(i, z); } x.stroke();
        for (let n = 0; n < 4; n++) { const m = Math.sin(t / 520 + k * 2.3 + n * 1.7), b = (9 + u * 46) * (.45 + .55 * Math.abs(m)), cx = X + Math.sin(k * 4.1 + n * 2.6 + t / 1300) * (8 + u * 58); x.strokeStyle = `rgba(255,236,196,${(.6 - .46 * u) * (l < .02 ? .15 : 1) * (.4 + .6 * Math.abs(m))})`; x.lineWidth = 1.4 + u * 2.4; x.beginPath(); x.moveTo(cx - b / 2, y + n * 2.4); x.lineTo(cx + b / 2, y + n * 2.4); x.stroke(); }
      }
      if (son) { el('pcLum').parentNode.style.setProperty('--y', lim(ys - 38, 70, y0 - 90) + 'px'); el('pcVol').parentNode.style.setProperty('--y', y0 + 20 + 'px'); }
    }
    const tick = t => {   // 30 images/s suffisent à l'accueil, toute la fluidité pendant les réglages ; rien quand la mer n'est pas à l'écran
      raf = 0; const md = mode(); cv.style.display = md ? 'block' : ''; if (!md) return;
      if (md === 'son' || t - last > (still() ? 250 : 30)) { last = t; draw(still() ? 0 : t, md); } raf = requestAnimationFrame(tick);
    };
    S.wake = () => { if (!raf) raf = requestAnimationFrame(tick); };
    const seen = new MutationObserver(S.wake); for (const n of [el('home'), el('lock'), el('pcSheet'), document.body]) seen.observe(n, { attributes: true, attributeFilter: ['class'] }); document.addEventListener('visibilitychange', S.wake);
    const set = e => { const y = e.clientY / innerHeight; if (grab === 's') { if (!el('pcLum').disabled) slidePc('brightness', Math.round(lim((hy + .05 - y) / (hy - .05) * 100, 0, 100))); } else if (!el('pcVol').disabled) slidePc('volume', Math.round(lim((.62 - y) / .32 * 100, 0, 100))); };
    cv.addEventListener('pointerdown', e => { if (mode() !== 'son') return; grab = e.clientY / innerHeight < hy - .035 ? 's' : 'm'; cv.setPointerCapture(e.pointerId); if (grab === 's') set(e); });
    cv.addEventListener('pointermove', e => { if (grab) set(e); }); cv.addEventListener('pointerup', () => { grab = null; }); cv.addEventListener('pointercancel', () => { grab = null; });
    S.dock = on => { if (on) el('pcSheet').prepend(cv); else if (cv.parentNode !== document.body) document.body.append(cv); S.wake(); };
    return S;
  })();
  async function saveOrder(ws) {
    try { await api('/api/windows/order', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ hwnds: ws.filter(w => w.hwnd).map(w => w.hwnd) }) }); }
    catch (e) { toast('Ordre non changé : ' + e.message); }
    sorting = false; sig = ''; refresh(false);
  }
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
    const drop = keep => {
      if (!g) return; clearTimeout(g.timer); const { i, k, up } = g; g = null; if (!up) return;
      groups[i].forEach(e => e.classList.remove('lift'));
      if (!keep || k === i) { groups.forEach((els, j) => { move(j, 0); els.forEach(e => { e.style.zIndex = ''; }); }); floor.classList.remove('sorting'); sorting = false; return; }
      move(i, (k - i) * gap); buzz('click');
      const order = L.slice(0, m); order.splice(k, 0, order.splice(i, 1)[0]);
      saveOrder(order);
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
    const img = new Image();
    img.onload = () => {
      el('skinHome').querySelectorAll(`.pic[data-k="${key}"]`).forEach(p => { p.style.backgroundImage = `url(${url})`; });
      const t = tiles.get(key); if (t) t.ar = img.naturalWidth / img.naturalHeight; if (live && live.id === id) live.photo(key, img);
    };
    img.src = url;
  }
  function render(force) {
    const h = el('skinHome'); if (sorting || !el('home').classList.contains('on') || homeTab !== 'run') return;
    const L = list(), s = [id, innerWidth, innerHeight, ...L.map(w => [w.key, w.title, w.minimized].join())].join('|');
    if (s === sig && !force) return;
    if (live && live.id === id && live.box.isConnected) {   // mêmes fenêtres : on change les titres sans rien redessiner
      if (live.busy()) return; if (live.same(L)) { sig = s; live.update(L); return; }
    }
    const old = h.querySelector('.stack, .bands'), y = old ? old.scrollTop : 0;
    sig = s; live = null; h.textContent = ''; h.classList.toggle('enter', !!force); HOME[id](h, L);
    const now = h.querySelector('.stack, .bands'); if (now) now.scrollTop = y;
    for (const w of L) { const t = tiles.get(w.key); if (t && t.url && !w.minimized) paint(w.key, t.url); }
  }
  addEventListener('resize', () => render(false));

  // ---- Menu de la bulle ----
  // Lévitation : la bulle se colle au bord le plus proche et les actions s'ouvrent en arc vers le centre de l'écran
  const R = 166, roomy = () => innerHeight >= 2 * R + 210 && innerWidth >= 330;
  function fabAt(pos) {
    if (GLIDE.includes(id)) return { left: false, x: innerWidth - 52 - 18, y: innerHeight - 52 - 22 };   // la croix se range sous le menu
    if (id !== 'levitation' || !roomy()) return null;
    const left = pos.fx < .5;
    return { left, x: left ? 22 : innerWidth - 52 - 22, y: Math.min(Math.max(pos.fy * (innerHeight - 52), R + 95), innerHeight - R - 52 - 62) };
  }
  function placeMenu(f) {
    const m = el('fsMenu');
    m.classList.toggle('flat', (id === 'levitation' || id === 'horizon') && !roomy()); m.style.left = m.style.top = '';
    if (id === 'horizon' && roomy()) { arc(m); return true; }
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
  function arc(m) {   // Horizon : les actions sont posées sur une planète qui se lève en bas de l'écran
    const b = [...m.querySelectorAll('button:not(#fsClose)')].filter(n => getComputedStyle(n).display !== 'none'), up = Math.ceil(b.length / 2);
    b.forEach((n, i) => {
      const top = i < up, c = top ? up : b.length - up, r = top ? 486 : 372, side = Math.min(innerWidth / 2 - 42, top ? 164 : 130), a = Math.asin(side / r) * (c > 1 ? 2 * (top ? i : i - up) / (c - 1) - 1 : 0);
      n.style.left = 530 + r * Math.sin(a) + 'px'; n.style.top = 530 - r * Math.cos(a) + 'px';
    });
  }
  function head() {
    if (!current) return; const a = appName(current), st = current.size ? SIZE_LABEL[current.size] : 'Taille d\'origine';
    const [b, sp] = el('menuHead').children; b.textContent = a; sp.textContent = current.title;
    const [l, r] = el('deckLcd').children; l.textContent = a; r.textContent = st;
    el('fsTabs').querySelector('.st').textContent = windows.length || '';
  }
  // Après ces actions, on veut voir l'écran du PC : le menu se referme
  el('fsMenu').addEventListener('click', e => { const b = e.target.closest('button'); if (b && ['fsPad', 'fsKeys'].includes(b.id)) toggleMenu(false); });

  // Volets : dans le menu aussi, on glisse le doigt puis on lâche sur l'action voulue (un simple appui marche toujours)
  (() => {
    const m = el('fsMenu'); let g = null;
    const aim = e => { const b = [...m.querySelectorAll('button')].find(n => { const r = n.getBoundingClientRect(); return r.width && e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY < r.bottom + 4; }) || null; if (b !== g.b) { if (g.b) g.b.classList.remove('aim'); if (b) { b.classList.add('aim'); if (g.b) buzz('tick'); } g.b = b; } };
    m.addEventListener('pointerdown', e => { if (id !== 'volets') return; g = { x: e.clientX, y: e.clientY, b: null }; aim(e); });
    m.addEventListener('pointermove', e => { if (!g) return; if (!g.far) { if (Math.hypot(e.clientX - g.x, e.clientY - g.y) < 10) return; g.far = true; try { m.setPointerCapture(e.pointerId); } catch (x) {} } aim(e); });
    const end = ok => { if (!g) return; const { b, far } = g; g = null; if (b) b.classList.remove('aim'); if (ok && far && b) { buzz('click'); b.click(); } };
    m.addEventListener('pointerup', () => end(true)); m.addEventListener('pointercancel', () => end(false));
  })();
  // Panneau « Son et luminosité » : le remplissage des curseurs suit leur valeur ; dans Horizon, la mer passe dans le panneau
  const levels = () => { for (const r of el('pcSheet').querySelectorAll('input[type=range]')) r.style.setProperty('--v', r.value + '%'); };
  el('pcSheet').addEventListener('input', levels);

  // ---- Choix du style (Paramètres) ----
  const tell = () => { const A = window.HoverApp; if (A && A.setLook) A.setLook(id, localStorage.getItem('rd_haptic') !== 'non'); };   // « Mes PC », dans l'application, prend le même style
  function set(k) {
    if (!SKINS[k]) return; id = k; root.dataset.skin = k; tell();
    localStorage.setItem('rd_skin', k); sig = ''; live = null; ambi.textContent = ''; el('skinHome').textContent = ''; const m = el('fsMenu'); m.classList.remove('flat'); m.querySelectorAll('button').forEach(b => { b.style.left = b.style.top = ''; });
    tint(); pick();
  }
  function pick() {
    const p = el('skinPick'); p.textContent = '';
    for (const [k, s] of Object.entries(SKINS)) { const b = mk('button', k === id ? 'on' : ''); b.setAttribute('aria-pressed', k === id); b.innerHTML = `<svg viewBox="0 0 120 76" aria-hidden="true">${s.svg}</svg>`; add(b, mk('b', '', s.nom), mk('small', '', s.txt)); b.onclick = () => set(k); p.append(b); }
  }
  const tint = () => { document.querySelector('meta[name=theme-color]').content = SKINS[id].bar; };
  tint(); pick(); tell(); Sea.wake();
  return { tell, levels, big: w => GLIDE.includes(id) && w.key === (sel === null ? windows[0] && windows[0].key : sel), sheet: on => { levels(); Sea.dock(on && id === 'horizon'); }, set, render, paint, head, fabAt, placeMenu, name: () => SKINS[id].nom, apps: () => { if (id === 'levitation') drawDock(el('skinHome').querySelector('.dock')); },
    wait: () => { const h = el('skinHome'); if (!h.firstChild) h.append(mk('p', 'wait', 'Connexion au PC…')); } };
})();
