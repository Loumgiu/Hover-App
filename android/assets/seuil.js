// « Mes PC », l'animation de lancement et celle du choix d'un PC, une par style. Cette page vit dans l'application et se pose par-dessus celle du PC.
// launch(style, pcs, place ou null) : au démarrage, vers ce PC ou vers la liste. list() : retour à la liste. onPick(place) : un PC est touché.
// L'hôte répond arrive([rectangles de l'accueil]) quand la page du PC est prête dessous, ou fail(texte) si le PC ne répond pas.
window.Seuil = (() => {
  const host = document.createElement('div'), sh = host.attachShadow({ mode: 'open' }), css = document.createElement('link'), r = document.createElement('div');
  host.id = 'seuil'; css.rel = 'stylesheet'; css.href = 'seuil.css'; r.className = 'r'; sh.append(css, r); document.body.append(host);
  const S = { slow: .8, pcs: [], onPick() {}, onEdit() {}, onAdd() {}, onReveal() {}, onClose() {}, buzz() {} };
  const OUT = 'cubic-bezier(.2, .85, .25, 1)', INOUT = 'cubic-bezier(.6, 0, .2, 1)', SNAP = 'cubic-bezier(.3, 1.4, .45, 1)', IN = 'cubic-bezier(.55, 0, .9, .5)';
  const q = s => r.querySelector(s), all = s => [...r.querySelectorAll(s)], R = e => e.getBoundingClientRect(), W = () => innerWidth, H = () => innerHeight;
  const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  let st = 'levitation', run = [], loops = [], gen = 0, phase = '', card = null, rush = false, wake = null;

  const HUE = [['#7a2f9a', '#d0503a'], ['#1f5fa8', '#2aa58f'], ['#a8324e', '#e08a3c'], ['#3c3a9a', '#8a4fc4']], SLAT = ['#0c6ea8', '#c91f5f', '#1f7a56', '#7a3fb0', '#b3471d'];
  const BAND = [['#2438ff', '#fff'], ['#ff4a36', '#101014'], ['#ffc2d6', '#101014'], ['#f4f4f0', '#101014']], SLAB = [['#ff8a6b', '#ffd2b8'], ['#6fc7d6', '#d5f2ee'], ['#f2c14e', '#fbe9b8'], ['#8a9cf0', '#dfe2ff']];
  const colors = i => st === 'affiche' ? { c: BAND[i % 4][0], e: BAND[i % 4][1] } : st === 'volets' ? { c: SLAT[i % 5] } : { h1: (st === 'levitation' ? SLAB : HUE)[i % 4][0], h2: (st === 'levitation' ? SLAB : HUE)[i % 4][1] };
  const paint = (e, i) => { for (const [k, v] of Object.entries(colors(i))) e.style.setProperty('--' + k, v); };
  const DAL = '<div class="dal"><i></i><i></i><i></i></div>';
  const knob = () => { const p = (a, l) => `${(150 + l * Math.cos(a * Math.PI / 180)).toFixed(1)} ${(150 + l * Math.sin(a * Math.PI / 180)).toFixed(1)}`; let t = ''; for (let a = 0; a < 360; a += 10) t += `<path d="M${p(a, 106)}L${p(a, a % 30 ? 112 : 118)}" stroke-width="${a % 30 ? 1.3 : 2.6}"/>`;
    return `<svg viewBox="24 24 258 258"><defs><linearGradient id="g" x2="1" y2="1"><stop stop-color="#4a4d4b"/><stop offset="1" stop-color="#1b1d1c"/></linearGradient></defs><g stroke="#1d1f1e">${t}</g><circle cx="156" cy="160" r="96" fill="#000" opacity=".16"/><circle cx="150" cy="150" r="96" fill="#111"/><circle cx="150" cy="150" r="82" fill="url(#g)"/><g class="rot" style="transform-origin:150px 150px"><rect x="145" y="74" width="10" height="34" rx="5" fill="#f2541b"/></g></svg>`; };
  const FOND = {
    immersion: () => '<span><i></i></span><span><i></i></span><span><i></i></span>',
    horizon: () => { let m = ''; for (let i = 0; i < 9; i++) m += `<i style="top:${3 + i * i * 1.15}%;width:${26 + i * 15}px;margin-right:${-13 - i * 7.5}px;opacity:${.7 - i * .06};animation-delay:${-i * .7}s"></i><s style="top:${2 + i * i * 1.2}%;animation-delay:${-i * 1.1}s"></s>`;
      return `<div class="nuit"></div><div class="jour"></div><div class="soleil"></div><div class="mer">${m}</div>`; } };
  const DECOR = {
    levitation: () => [0, 1, 2].map(i => `<div class="deco" style="--h1:${SLAB[i][0]};--h2:${SLAB[i][1]}">${DAL}</div>`).join(''),
    machine: () => `<div class="roue">${knob()}</div>`,
    affiche: () => BAND.map(([c], i) => `<div class="bd" style="--c:${c};top:${i * 25}%">${i ? '' : ''}</div>`).join('') + '<div class="bd nom" style="--c:none;top:37.5%"><b>Hover</b></div>',
    volets: () => SLAT.map((c, i) => `<div class="la" style="--c:${c};left:calc(10px + ${i} * ((100% - 44px) / 5 + 6px))"></div>`).join('') };

  function build() {
    stopAll(); r.dataset.st = st; r.className = 'r'; r.textContent = '';
    r.innerHTML = `<div class="fond">${FOND[st] ? FOND[st]() : ''}</div><div class="pcs">${st === 'machine' ? '<div class="lcd"><div class="scr"><p><span class="g">Mes PC</span><span class="d"></span></p><b></b><div class="jauge"></div><p class="n"></p><div class="noir"></div></div></div>' : ''}<h1>Mes PC</h1><p class="note" role="status"></p><div class="liste"></div></div><div class="voile"></div><div class="centre"><div class="grand"></div><div class="att"></div></div><div class="dl">${DECOR[st] ? DECOR[st]() : ''}</div><b class="wm">H<i>o</i>ver</b>`;
    const l = q('.liste');
    S.pcs.forEach((p, i) => {
      const e = document.createElement('div'); e.className = 'pc'; e.dataset.slot = p.slot; e.style.setProperty('--i', i); paint(e, i);
      const c = document.createElement('button'), b = document.createElement('b'), s = document.createElement('span'), m = document.createElement('button');
      c.className = 'choix'; b.textContent = p.name; s.className = 'etat'; c.append(b, s); m.className = 'mod'; m.textContent = 'Modifier'; m.setAttribute('aria-label', 'Modifier ' + p.name);
      if (st === 'levitation') e.innerHTML = `<div class="ombre" style="left:20px"></div><div class="deco"><div class="flot">${DAL}</div></div>`;
      const box = st === 'horizon' ? e.appendChild(Object.assign(document.createElement('div'), { className: 'bouee' })) : e; box.append(c, m);
      c.onclick = () => pick(p.slot); m.onclick = () => S.onEdit(p.slot); l.append(e);
    });
    const a = document.createElement('div'); a.className = 'pc add'; a.style.setProperty('--i', S.pcs.length); a.innerHTML = `${st === 'levitation' ? `<div class="deco">${DAL}</div>` : ''}${st === 'horizon' ? '<div class="bouee">' : ''}<button class="choix"><b>Ajouter un PC</b></button>`; a.querySelector('button').onclick = () => S.onAdd(); l.append(a);
    state(); fit();
  }
  const say = (t, non) => { const n = q('.note'); if (!n) return; n.textContent = t || 'Choisis l\'ordinateur à contrôler.'; n.classList.toggle('non', !!non); if (st === 'machine') screen('Mes PC', S.pcs.filter(p => p.up).length + '/' + S.pcs.length, non ? 'Pas de réponse' : 'Choisis', t || 'l\'ordinateur à contrôler'); };
  const screen = (g, d, b, n) => { q('.scr .g').textContent = g; q('.scr .d').textContent = d; const e = q('.scr b'); e.textContent = b; e.style.fontSize = Math.min(58, (R(q('.scr')).width - 26) / b.length / .41) + 'px'; q('.scr .n').textContent = n; };
  const state = () => { if (st === 'machine' && phase === 'liste') q('.scr .d').textContent = S.pcs.filter(p => p.up).length + '/' + S.pcs.length; S.pcs.forEach(p => { const e = q(`.pc[data-slot="${p.slot}"]`); if (!e) return; e.classList.toggle('oui', p.up === true); e.querySelector('.etat').textContent = p.up === true ? 'En ligne' : p.up === false ? 'Éteint' : 'Recherche…'; }); };
  function fit() { if (st === 'affiche') all('.pc:not(.add) .choix b').forEach(b => { const c = b.parentNode; b.style.fontSize = '100px'; b.style.fontSize = Math.min(100 * (c.clientWidth - 34) / b.scrollWidth, c.clientHeight * .66, 170) + 'px'; }); }
  addEventListener('resize', () => { if (host.hasAttribute('on') && phase === 'liste') fit(); });

  // ---- Moteur ----
  const A = (e, k, d, wait = 0, easing = OUT) => { if (!e) return null; const a = e.animate(k, { duration: d * S.slow, delay: wait * S.slow, easing, fill: 'both' }); run.push(a); if (rush) a.finish(); return a; };
  const loop = (e, k, d, o = {}) => { const a = e.animate(k, { duration: d, iterations: Infinity, ...o }); loops.push(a); return a; };
  const done = () => Promise.all(run.map(a => a.finished.catch(() => {})));
  const stopLoops = () => { loops.forEach(a => a.cancel()); loops = []; };
  const stopAll = () => { gen++; rush = false; stopLoops(); run.forEach(a => a.cancel()); run = []; };
  const pause = d => new Promise(k => { wake = k; setTimeout(k, d * S.slow); });
  const cut = (b, rad) => { const p = v => Math.max(0, v).toFixed(1) + 'px'; return `inset(${p(b.top)} ${p(W() - b.right)} ${p(H() - b.bottom)} ${p(b.left)} round ${rad}px)`; }, FULL = 'inset(0px 0px 0px 0px round 0px)';
  const txtR = e => { const g = document.createRange(); g.selectNodeContents(e); return g.getBoundingClientRect(); };
  const from = (e, to) => { const a = R(e); return [to.left + to.width / 2 - a.left - a.width / 2, to.top + to.height / 2 - a.top - a.height / 2]; };   // décalage qui amène e au centre de « to »
  const middle = (y = .5) => ({ left: 0, width: W(), top: H() * y, height: 0 });
  const logo = (y, z) => { const e = q('.wm'), [x, dy] = from(e, middle(y)); return `translate(${x}px, ${dy}px) scale(${z * W() * (W() > H() ? .5 : 1) / R(e).width})`; };
  const hideHead = () => { for (const e of [q('.wm')]) A(e, { opacity: [0, 1] }, 260); };

  // ---- Arrivée des PC à l'écran ----
  const soft = (w = 0) => { if (phase === 'lance') w += 230;   // le titre attend que le logo soit passé
    ['h1', '.note'].forEach((s, i) => A(q(s), { opacity: [0, 1], translate: ['0 10px', '0 0'] }, 300, w + i * 40)); };
  const melt = () => { soft(); all('.pc').forEach(e => A(e, { opacity: [0, 1] }, 130, 330)); };   // les bandes du lancement sont devenues les PC
  const morph = (els, to) => els.forEach((e, i) => { const t = to[Math.min(i, to.length - 1)], a = R(e); if (t) A(e, { transform: ['none', `translate(${t.left - a.left}px, ${t.top - a.top}px) scale(${t.width / a.width}, ${t.height / a.height})`] }, 340, 0, INOUT); A(e, i < to.length ? { opacity: [1, 0] } : { opacity: [1, 0], zIndex: [0, 0] }, i < to.length ? 130 : 200, i < to.length ? 380 : 60); });
  const ENTER = {
    levitation(w) { soft(w); all('.pc').forEach((e, i) => { A(e.querySelector('.deco'), { translate: ['0 90px', '0 0'], opacity: [0, 1] }, 460, w + i * 60, SNAP); A(e.querySelector('.choix'), { opacity: [0, 1] }, 260, w + 160 + i * 60); A(e.querySelector('.mod'), { opacity: [0, 1] }, 260, w + 200 + i * 60); A(e.querySelector('.ombre'), { opacity: [0, 1] }, 300, w + 160); }); },
    machine(w) { all('.pc > button').forEach((e, i) => A(e, { translate: ['0 46px', '0 0'], opacity: [0, 1] }, 360, w + i * 45, SNAP)); },
    affiche(w) { if (phase === 'lance') return melt(); soft(w); all('.pc').forEach((e, i) => A(e, { translate: [e.classList.contains('add') ? '0 100%' : '100% 0', '0 0'] }, 380, w + i * 60)); },
    immersion(w) { soft(w); all('.pc').forEach((e, i) => A(e, { translate: ['0 60px', '0 0'], scale: [.92, 1], opacity: [0, 1] }, 460, w + i * 70)); },
    volets(w) { if (phase === 'lance') return melt(); soft(w); all('.pc').forEach((e, i) => { const [x] = from(e, middle()); A(e, { transform: [`translateX(${x}px) scaleX(.06)`, 'none'] }, 480, w + i * 35, SNAP); [...e.children].forEach(n => A(n, { opacity: [0, 1] }, 200, w + 260 + i * 35)); }); },
    horizon(w) { soft(w); const y = H() * .56; all('.pc').forEach((e, i) => { const b = R(e); A(e, { transform: [`translateY(${y - b.bottom}px) scale(.22)`, 'none'], opacity: [0, 1] }, 560, w + (S.pcs.length - i) * 60); }); } };

  // ---- Lancement : a = le logo et son décor, b = vers la liste ----
  const LOGO = {
    levitation() {
      const o = q('.wm i'), T = logo(.3, .52); A(q('.wm'), [{ transform: T, opacity: 0 }, { transform: T, opacity: 1 }], 200, 60); A(o, { transform: ['translateY(0)', 'translateY(-8px)'] }, 380, 300, SNAP);
      all('.dl .deco').forEach((e, i) => { e.style.cssText += `left:${W() / 2 - 14}px;top:${H() * .62 - i * 34}px`; A(e, { translate: [`0 ${H() * .6}px`, '0 0'] }, 480, i * 80, SNAP); }); return 640; },
    machine() { hideHead(); screen('', '', '', ''); const b = q('.scr b'); A(q('.noir'), [{ opacity: 1 }, { opacity: 1, offset: .5 }, { opacity: .3, offset: .55 }, { opacity: .9, offset: .7 }, { opacity: 0 }], 260, 0, 'linear');
      screen('Bonjour', '', 'Hover', ''); A(b, { clipPath: ['inset(0 100% 0 0)', 'inset(0 0 0 0)'] }, 300, 240, 'steps(5)'); A(q('.roue'), { opacity: [0, 1] }, 160); A(q('.roue .rot'), { transform: ['rotate(-300deg)', 'rotate(0deg)'] }, 640, 60, INOUT); return 640; },
    affiche() { A(q('.wm'), { opacity: [0, 0] }, 10); all('.dl .bd:not(.nom)').forEach((e, i) => A(e, { translate: [i % 2 ? '-101% 0' : '101% 0', '0 0'] }, 300, i * 65)); const n = q('.nom b'); n.style.fontSize = '100px'; n.style.fontSize = Math.min(100 * (W() - 30) / n.scrollWidth, H() * .7) + 'px'; A(n, { translate: ['0 -50%', '0 -50%'], scale: [1.35, 1], opacity: [0, 1] }, 260, 280, OUT); return 640; },
    immersion() { all('.fond i').forEach((e, i) => A(e, { scale: [.04, 1], opacity: [0, 1] }, 760, i * 60)); const T = logo(.47, .46); A(q('.wm'), [{ transform: T + ' scale(.86)', opacity: 0 }, { transform: T, opacity: 1 }], 460, 120); return 640; },
    volets() { const T = logo(.47, .58); A(q('.wm'), [{ transform: T, opacity: 0 }, { transform: T, opacity: 1 }], 160); all('.la').forEach((e, i) => { const [x] = from(e, middle()); A(e, [{ transform: `translate(${x + R(e).width * .475}px, ${R(e).height / 2}px) scale(.05, 0)` }, { transform: `translate(${x + R(e).width * .475}px, 0px) scale(.05, 1)`, offset: .3, easing: SNAP }, { transform: 'none' }], 520, 220 + Math.abs(i - 2) * 25); }); A(q('.wm'), { opacity: [1, 0] }, 90, 300); return 720; },
    horizon() { A(q('.soleil'), { translate: ['0 130px', '0 0'] }, 900); A(q('.jour'), { opacity: [0, 1] }, 800, 60, 'linear'); A(q('.mer'), { filter: ['brightness(.5)', 'brightness(1)'] }, 800, 60, 'linear'); const T = logo(.2, .52); A(q('.wm'), [{ transform: T + ' translateY(22px)', opacity: 0 }, { transform: T, opacity: 1 }], 480, 80); return 680; } };
  const home = d => { const e = q('.wm'); if (getComputedStyle(e).opacity < .5) A(e, { transform: ['none', 'none'], opacity: [0, 1] }, 220, 60); else A(e, { transform: ['none'], opacity: [1, 1] }, d, 0, INOUT); };   // le mot rejoint sa place sur l'accueil
  const LEAVE = {   // le décor du lancement s'efface
    levitation(list) { const C = list ? all('.pc .deco') : []; all('.dl .deco').forEach((e, i) => { const t = C[C.length - 1 - i]; if (t) { const a = R(e.firstChild), b = R(t.querySelector('.dal')); A(e, { translate: [`0 0`, `${b.left - a.left}px ${b.top - a.top}px`] }, 420, (2 - i) * 40, INOUT); } A(e, { opacity: [1, 0] }, 160, t ? 340 : 60); }); },
    machine(list, to) { if (list) A(q('.roue'), { scale: [1, .7], opacity: [1, 0] }, 240, 0, IN); else { const a = R(q('.roue')), k = to[1] || a; A(q('.roue'), { transform: ['none', `translate(${k.left + k.width / 2 - a.left - a.width / 2}px, ${k.top + k.height / 2 - a.top - a.height / 2}px) scale(${k.width / a.width})`] }, 320, 0, INOUT); A(q('.roue'), { opacity: [1, 0] }, 120, 330); } },
    affiche(list, to) { morph(all('.dl .bd:not(.nom)'), list ? all('.pc:not(.add)').map(R) : to); A(q('.nom'), { opacity: [1, 0] }, 150); }, immersion() {}, horizon() {},
    volets(list, to) { morph(all('.la'), list ? all('.pc:not(.add)').map(R) : to); } };

  // ---- Choix d'un PC ----
  const veil = (e, rad) => { const v = q('.voile'); paint(v, +e.style.getPropertyValue('--i')); paint(q('.centre'), +e.style.getPropertyValue('--i')); v.style.visibility = 'visible'; A(v, { clipPath: [cut(R(e), rad), FULL] }, 400, 0, INOUT); if (st !== 'immersion') A(q('.wm'), { color: [getComputedStyle(q('.wm')).color, st === 'affiche' ? getComputedStyle(v).getPropertyValue('--e') : '#fff'] }, 160, 180); };
  const fly = (e, txt, vertical) => {   // le nom du PC quitte sa carte et vient au centre
    const g = q('.grand'), b = e.querySelector('.choix b'); q('.centre').style.visibility = 'visible'; g.textContent = txt; g.style.fontSize = '100px'; g.style.fontSize = Math.min(st === 'affiche' ? 190 : 64, 100 * (W() - 48) / g.scrollWidth, H() * .4) + 'px';
    const a = txtR(b), c = R(g), [x, y] = from(g, a), z = (vertical ? a.height : a.width) / c.width; A(g, { transform: [`translate(${x}px, ${y}px) rotate(${vertical ? -90 : 0}deg) scale(${z})`, 'none'] }, 420, 0, INOUT); A(b, { opacity: [1, 0] }, 1);
  };
  const waitText = (name, w = 420) => { q('.centre').style.visibility = 'visible'; const t = q('.att'); t.textContent = 'Connexion' + (name ? ' à ' + name : '') + '…'; A(t, { opacity: [0, 1] }, 240, w); };
  const others = (e, k, d = 240) => all('.pc').filter(x => x !== e).forEach((x, i) => A(x, typeof k === 'function' ? k(x, i) : k, d, i * 30, IN));
  const PICK = {
    levitation(e, p) {
      const d = e.querySelector('.deco'), f = d.querySelector('.dal'), b = R(f), x = W() * .5 - b.left - b.width / 2, y = H() * .66 - b.top - b.height / 2;
      A(q('h1'), { opacity: [1, 0] }, 180); A(q('.note'), { opacity: [1, 0] }, 180); all('.choix, .mod, .ombre').forEach(n => A(n, { opacity: [1, 0] }, 160)); all('.pc .deco').forEach((n, i) => n !== d && A(n, { translate: ['0 0', '0 70px'], opacity: [1, 0] }, 260, 0, IN));
      d.style.zIndex = 5; A(d, [{ translate: '0 0', scale: 1 }, { translate: '0 -34px', scale: 1, offset: .35, easing: INOUT }, { translate: `${x}px ${y}px`, scale: 1.45 }], 520); waitText(p.name); },
    machine(e, p) { e.classList.add('va'); A(e.querySelector('.choix'), { transform: ['none', 'translateY(4px)', 'none'] }, 220); screen('Connexion', '', p.name, ''); A(q('.scr b'), { clipPath: ['inset(0 100% 0 0)', 'inset(0 0 0 0)'] }, 200, 60, `steps(${Math.min(9, p.name.length)})`); A(q('.jauge'), { clipPath: ['inset(0 100% 0 0)', 'inset(0 8% 0 0)'] }, 900, 120, 'steps(14)'); all('.pc > button').forEach((n, i) => A(n, { translate: ['0 0', '0 60px'], opacity: [1, 0] }, 240, 190 + (n.closest('.pc') === e ? 90 : i * 25), IN)); },
    affiche(e, p) { veil(e, 0); fly(e, p.name); waitText(); },
    immersion(e, p) { veil(e, 32); fly(e, p.name); waitText(); others(e, { opacity: [1, 0], scale: [1, .94] }); A(q('h1'), { opacity: [1, 0] }, 180); A(q('.note'), { opacity: [.85, 0] }, 180); },
    volets(e, p) { veil(e, 16); fly(e, p.name, true); waitText(); },
    horizon(e, p) {
      A(q('h1'), { opacity: [1, 0] }, 180); A(q('.note'), { opacity: [1, 0] }, 180); others(e, (x, i) => ({ transform: ['none', `translate(${i % 2 ? 90 : -90}%, 60px) scale(1.7)`], opacity: [1, 0] }), 420);
      const b = R(e); A(e, [{ transform: 'none', opacity: 1 }, { opacity: 1, offset: .55 }, { transform: `translateY(${H() - b.top}px) scale(2.1)`, opacity: 0 }], 520, 0, IN); A(q('.fond'), { transform: ['none', 'scale(1.32)'] }, 900, 0, INOUT); fly(e, p.name); waitText(); } };
  const bare = () => { for (const s of ['.pcs', '.fond']) q(s).style.visibility = 'hidden'; if (st !== 'immersion') A(q('.wm'), { color: getComputedStyle(host).color && [getComputedStyle(q('.wm')).color, '#111'] }, 200, 60); };   // le voile couvre tout : derrière lui, plus que l'accueil
  const REVEAL = {   // to : place de la fenêtre de devant (ou du socle, de l'écran…) sur l'accueil
    levitation(to) { const d = card && card.querySelector('.deco'); if (d) { const f = d.querySelector('.dal'), a = R(f), T = to || a, k = 1.45 * T.width / a.width, cur = getComputedStyle(d).translate.split(' ').map(parseFloat), b = d.getBoundingClientRect(), ox = b.left, oy = b.top; const nx = T.left + T.width / 2 - ox - (a.left + a.width / 2 - ox) * k / 1.45, ny = T.top + T.height / 2 - oy - (a.top + a.height / 2 - oy) * k / 1.45;
      A(d, { translate: [`${cur[0]}px ${cur[1] || 0}px`, `${cur[0] + nx}px ${(cur[1] || 0) + ny}px`], scale: [1.45, k] }, 320, 0, INOUT); A(d, { opacity: [1, 0] }, 140, 300); } A(q('.fond'), { opacity: [1, 0] }, 60, 0); A(q('.centre'), { opacity: [1, 0] }, 140); },
    machine(to) { const l = q('.lcd'), b = R(l); all('.scr > p, .scr > b, .jauge').forEach(e => A(e, { opacity: [1, 0] }, 110, 240)); A(q('.jauge'), { clipPath: ['inset(0 8% 0 0)', 'inset(0 0 0 0)'] }, 80); if (to) A(l, { translate: ['0 0', `${to.left - b.left}px ${to.top - b.top}px`] }, 340, 40, INOUT); A(l, { opacity: [1, 0] }, 160, 340); A(q('.fond'), { opacity: [1, 0] }, 60); },
    affiche(to) { bare(); A(q('.voile'), { clipPath: [FULL, cut(to || { left: 0, right: W(), top: 0, bottom: H() * .5 }, 0)] }, 400, 0, INOUT); A(q('.voile'), { opacity: [1, 0] }, 160, 400); A(q('.centre'), { opacity: [1, 0], transform: ['none', 'translateX(-60%)'] }, 240, 0, IN); },
    immersion(to) { bare(); A(q('.voile'), { opacity: [1, 0] }, 420, 0, 'ease'); A(q('.centre'), { opacity: [1, 0], transform: ['none', 'scale(1.25)'] }, 260, 0, IN); },
    volets(to) { bare(); A(q('.voile'), { clipPath: [FULL, cut(to || { left: 10, right: W() * .58, top: 88, bottom: H() - 94 }, 16)] }, 400, 0, INOUT); A(q('.voile'), { opacity: [1, 0] }, 160, 400); A(q('.centre'), { opacity: [1, 0] }, 140); },
    horizon() { A(q('.fond'), { transform: ['scale(1.32)', 'none'] }, 420, 0, OUT); A(q('.fond'), { opacity: [1, 0] }, 340, 80, 'ease'); A(q('.centre'), { opacity: [1, 0], transform: ['none', 'translateY(-30px) scale(1.2)'] }, 260, 0, IN); } };

  // ---- Enchaînements ----
  const open = (k, pcs) => { st = k; S.pcs = pcs || S.pcs; host.setAttribute('on', ''); build(); };
  async function launch(k, pcs, to = null) {
    open(k, pcs); phase = 'lance'; const me = gen; await ready; if (me !== gen) return; say();
    if (still()) { A(r, { opacity: [0, 1] }, 220); if (to !== null) { q('.pcs').style.visibility = 'hidden'; await pause(300); if (me === gen) hold(); return; } await done(); return settle(me); }
    const P = q('.pcs'), only = st === 'machine' ? all('.pc') : [P]; only.forEach(e => { e.style.visibility = 'hidden'; });
    await pause(LOGO[st]()); if (me !== gen) return;
    if (to !== null) { rush = false; hold(); const p = S.pcs.find(x => x.slot === to); await pause(900); if (me === gen && phase === 'attend' && p && st !== 'machine') { q('.centre').style.cssText += ';place-content:end center;padding:0 20px 9vh'; waitText(p.name, 0); } return; }
    only.forEach(e => { e.style.visibility = ''; }); fit(); LEAVE[st](true); home(380); ENTER[st](st === 'levitation' ? 130 : 0); if (st === 'machine') say();
    if (st === 'levitation') all('.pc .deco').slice(-3).forEach(e => A(e, { opacity: [0, 1], translate: ['0 0', '0 0'] }, 120, 400));   // les plaques du lancement deviennent celles des PC
    await done(); settle(me);
  }
  const hold = () => { phase = 'attend'; };
  function settle(me) { if (me !== gen) return; rush = false; run.forEach(a => a.cancel()); run = []; q('.dl').textContent = ''; r.classList.remove('occupe'); phase = 'liste'; state(); }
  async function list(k, pcs, text) { open(k, pcs); phase = 'entre'; const me = gen; await ready; if (me !== gen) return; say(text, !!text); if (still()) A(r, { opacity: [0, 1] }, 200); else { q('.dl').textContent = ''; A(q('.fond'), { opacity: [0, 1] }, 160); if (st === 'machine') A(q('.lcd'), { opacity: [0, 1] }, 160); ENTER[st](40); } await done(); settle(me); }
  async function pick(slot) {
    const p = S.pcs.find(x => x.slot === slot), e = q(`.pc[data-slot="${slot}"]`); if (!p || phase !== 'liste') return;
    S.buzz(); phase = 'choisit'; card = e; r.classList.add('occupe'); const me = gen; S.name = p.name;
    if (still()) { screenOnly(p); } else PICK[st](e, p);
    S.onPick(slot); await done(); if (me === gen && phase === 'choisit') { phase = 'attend'; if (!still()) loop(st === 'machine' ? q('.jauge') : q('.att'), { opacity: [1, .45, 1] }, 1300); }
  }
  const screenOnly = p => { A(q('.pcs'), { opacity: [1, 0] }, 180); waitText(p.name, 150); };
  async function answered() { while (phase === 'choisit' || phase === 'lance') await new Promise(k => setTimeout(k, 30)); }
  async function reveal(all_ = [], plain = false) {   // l'accueil est prêt dessous : on s'efface pendant que ses fenêtres arrivent
    const me = gen; await answered(); if (me !== gen || phase !== 'attend' && phase !== 'choisit') return; phase = 'part'; stopLoops(); const direct = !card, to = all_[0];
    if (still() || plain) { S.onReveal(direct); A(r, { opacity: [1, 0] }, 260); await done(); return close(me); }
    if (direct) { home(400); LEAVE[st](false, all_); if (st === 'levitation' && to) all('.dl .deco').forEach((e, i) => { const [x, y] = from(e.firstChild, to); A(e, { translate: ['0 0', `${x}px ${y}px`] }, 380, 0, INOUT); }); if (st === 'machine') { q('.lcd').style.visibility = 'visible'; REVEAL.machine(to); } else A(q('.fond'), { opacity: [1, 0] }, st === 'affiche' ? 1 : 360, 0, 'ease'); }
    else REVEAL[st](to);
    S.onReveal(direct); await done(); close(me);
  }
  const close = me => { if (me !== gen) return; host.removeAttribute('on'); stopAll(); card = null; phase = ''; r.textContent = ''; S.onClose(); };
  async function fail(text) {   // le PC ne répond pas : tout repart en arrière vers la liste
    const me = gen; await answered(); if (me !== gen) return; if (phase !== 'attend') return list(st, S.pcs, text); phase = 'revient'; stopLoops(); if (!card) return list(st, S.pcs, text);
    run.forEach(a => a.reverse()); await done(); if (me !== gen) return; run.forEach(a => a.cancel()); run = []; q('.voile').style.visibility = q('.centre').style.visibility = 'hidden'; card.classList.remove('va'); card.querySelectorAll('.deco').forEach(d => { d.style.zIndex = ''; }); card = null; r.classList.remove('occupe'); say(text, true); state(); phase = 'liste'; S.buzz();
  }
  let eaten = false; r.addEventListener('click', e => { if (eaten) { eaten = false; e.stopPropagation(); e.preventDefault(); } }, true);   // l'appui qui passe l'animation ne doit pas ouvrir le PC apparu sous le doigt
  r.addEventListener('pointerdown', () => { eaten = phase !== 'liste'; if (phase === 'lance' || phase === 'entre') { rush = true; run.forEach(a => a.finish()); if (wake) wake(); } });   // un appui passe l'animation
  const ready = new Promise(k => { css.onload = css.onerror = k; });
  const arrive = (rects, plain) => reveal((rects || []).map(([left, top, width, height]) => ({ left, top, width, height, right: left + width, bottom: top + height })), plain);
  const up = (slot, on) => { for (const p of S.pcs) if (p.slot === slot) p.up = on; if (phase && phase !== 'part') state(); };
  return Object.assign(S, { launch, list, arrive, fail, up, state, loaded: ready, phase: () => phase, root: r, host });
})();
