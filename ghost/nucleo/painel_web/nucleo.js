/* GHOST — o Núcleo: anel de poeira em volta de uma estrela tapada (desenho animado em canvas).
   Usado pelo painel do PC e pelo app do celular:  const n = GhostNucleo.criar(canvas); n.estado("pensando"); */
(() => {
  "use strict";
  const calmo = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const ESTADOS = {
    espera:   { rotulo: "Em espera",      cor: "#8c8c8c", brilho: .42, giro: .25, raio: 1.00 },
    ouvindo:  { rotulo: "Ouvindo",        cor: "#ffffff", brilho: .85, giro: .55, raio: 1.10 },
    pensando: { rotulo: "Pensando",       cor: "#cfcfcf", brilho: .95, giro: 1.7, raio: 1.02 },
    falando:  { rotulo: "Falando",        cor: "#f2f2f2", brilho: .90, giro: .7,  raio: 1.05 },
    conversa: { rotulo: "Conversa ativa", cor: "#e6e6e6", brilho: .62, giro: .4,  raio: 1.04 },
    dormindo: { rotulo: "Dormindo",       cor: "#555555", brilho: .14, giro: .08, raio: .92 },
    erro:     { rotulo: "Erro",           cor: "#ff5a52", brilho: .80, giro: .9,  raio: 1.00 },
  };

  function criar(cv) {
    const cx = cv.getContext("2d");
    /* =========================================================
       NÚCLEO — anel de poeira em volta de uma estrela tapada
       (como as fotos de telescópio com coronógrafo: disco negro no centro,
       raios de luz em volta e um anel de poeira inclinado em brasa)
       ========================================================= */
    let alvo = ESTADOS.espera, atual = { brilho: .42, giro: .25, raio: 1, cor: [154, 135, 112] };
    const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
    let semente = 7331;
    const rnd = () => ((semente = (semente * 16807) % 2147483647) / 2147483647);
    const gauss = () => (rnd() + rnd() + rnd() - 1.5) / 1.5;

    // poeira do anel: posição no anel (ângulo) + desvio para dentro/fora (mais espalhado para fora)
    const anel = Array.from({ length: 2600 }, () => {
      const d = gauss();
      return { a: rnd() * Math.PI * 2, d: d < 0 ? d * .035 : d * .11, s: .6 + rnd() * 1.4, b: .35 + rnd() * .65 };
    });
    // grão de fundo (o "ruído" avermelhado da imagem)
    const grao = Array.from({ length: 3200 }, () => ({ x: rnd(), y: rnd(), s: .5 + rnd(), b: rnd() }));
    // raios em volta do disco
    const raios = Array.from({ length: 520 }, () => ({ a: rnd() * Math.PI * 2, l: .25 + Math.pow(rnd(), 2.2) * .9, b: .3 + rnd() * .7 }));
    // aglomerados de luz soltos no campo
    const nos = Array.from({ length: 5 }, () => ({ x: .15 + rnd() * .7, y: .55 + rnd() * .4, r: .012 + rnd() * .012 }));

    function desenhar(t) {
      const W = cv.width, H = cv.height, M = Math.min(W, H);
      const k = .05;
      atual.brilho += (alvo.brilho - atual.brilho) * k;
      atual.giro += (alvo.giro - atual.giro) * k;
      atual.raio += (alvo.raio - atual.raio) * k;
      const c2 = hex(alvo.cor); atual.cor = atual.cor.map((v, i) => v + (c2[i] - v) * k);
      const [cr, cg, cb] = atual.cor.map(Math.round);
      const B = atual.brilho;
      const fala = alvo === ESTADOS.falando && !calmo ? Math.max(0, Math.sin(t / 110) * .5 + Math.sin(t / 47) * .5) : 0;
      const respira = calmo ? 0 : Math.sin(t / 1100) * .5 + .5;
      const erro = alvo === ESTADOS.erro;

      // fundo: negro com névoa avermelhada e grão
      cx.fillStyle = "#070302"; cx.fillRect(0, 0, W, H);
      let g = cx.createRadialGradient(W * .5, H * .5, 0, W * .5, H * .5, M * .75);
      g.addColorStop(0, `rgba(${erro ? 140 : 130},${erro ? 18 : 40},12,${.6 * B + .25})`);
      g.addColorStop(1, "rgba(20,5,2,0)");
      cx.fillStyle = g; cx.fillRect(0, 0, W, H);
      for (const p of grao) {
        const v = p.b * (.25 + .5 * B);
        cx.fillStyle = `rgba(${200 + 55 * p.b | 0},${60 + 90 * p.b * p.b | 0},25,${v * .9})`;
        cx.fillRect(p.x * W, p.y * H, p.s * M * .0028, p.s * M * .0028);
      }
      for (const n of nos) {
        g = cx.createRadialGradient(n.x * W, n.y * H, 0, n.x * W, n.y * H, n.r * M);
        g.addColorStop(0, `rgba(255,170,80,${.35 * B})`); g.addColorStop(1, "rgba(255,120,40,0)");
        cx.fillStyle = g; cx.beginPath(); cx.arc(n.x * W, n.y * H, n.r * M, 0, Math.PI * 2); cx.fill();
      }

      // anel de poeira inclinado, com a estrela fora do centro dele
      const X = W * .5, Y = H * .52;
      const rx = M * .40 * atual.raio, ry = M * .25 * atual.raio, inclina = -0.52;
      const ox = M * .03, oy = -M * .05;                                  // centro do anel deslocado da estrela
      if (!calmo) for (const p of anel) p.a += .0009 * (.3 + atual.giro);
      cx.save(); cx.translate(X + ox, Y + oy); cx.rotate(inclina);
      cx.globalCompositeOperation = "lighter";
      for (const p of anel) {
        const lado = .55 + .45 * Math.cos(p.a - 2.6);                     // um lado do anel mais brilhante
        const px = Math.cos(p.a) * rx * (1 + p.d), py = Math.sin(p.a) * ry * (1 + p.d);
        const a = p.b * lado * (.3 + .9 * B) * (1 - Math.min(1, Math.abs(p.d) * 5));
        cx.fillStyle = `rgba(255,${Math.round(150 + 90 * lado * p.b)},${Math.round(90 + 110 * lado * lado)},${a})`;
        const tam = p.s * M * .0032;
        cx.fillRect(px, py, tam, tam);
      }
      cx.restore();

      // raios em volta do disco (luz da estrela vazando pela borda)
      const rd = M * .145;
      cx.save(); cx.translate(X, Y); cx.globalCompositeOperation = "lighter";
      for (const r of raios) {
        const l = rd * (1 + r.l * (.55 + .5 * B + .35 * fala));
        const x1 = Math.cos(r.a) * rd * .96, y1 = Math.sin(r.a) * rd * .96;
        const x2 = Math.cos(r.a) * l, y2 = Math.sin(r.a) * l;
        g = cx.createLinearGradient(x1, y1, x2, y2);
        g.addColorStop(0, `rgba(255,${erro ? 120 : 240},${erro ? 110 : 215},${r.b * (.25 + .6 * B)})`);
        g.addColorStop(1, "rgba(255,180,120,0)");
        cx.strokeStyle = g; cx.lineWidth = M * .0022;
        cx.beginPath(); cx.moveTo(x1, y1); cx.lineTo(x2, y2); cx.stroke();
      }
      cx.globalCompositeOperation = "source-over";

      // disco negro (o "tapa-sol") e a estrela no meio
      cx.fillStyle = "#000"; cx.beginPath();
      for (let i = 0; i <= 64; i++) {                                      // borda levemente irregular
        const a = (i / 64) * Math.PI * 2, rr = rd * (1 + .025 * Math.sin(a * 7) + .015 * Math.sin(a * 13));
        i ? cx.lineTo(Math.cos(a) * rr, Math.sin(a) * rr) : cx.moveTo(Math.cos(a) * rr, Math.sin(a) * rr);
      }
      cx.fill();
      const pulso = .6 + .25 * respira + .6 * fala + (alvo === ESTADOS.ouvindo ? .3 : 0);
      g = cx.createRadialGradient(0, 0, 0, 0, 0, M * .03 * pulso);
      g.addColorStop(0, `rgba(255,255,255,${.6 + .4 * B})`);
      g.addColorStop(.35, `rgba(${cr},${cg},${cb},${.5 * B})`);
      g.addColorStop(1, "rgba(0,0,0,0)");
      cx.fillStyle = g; cx.beginPath(); cx.arc(0, 0, M * .03 * pulso, 0, Math.PI * 2); cx.fill();
      cx.fillStyle = "#fff"; cx.beginPath(); cx.arc(0, 0, M * .009, 0, Math.PI * 2); cx.fill();
      cx.restore();

      // pensando: um ponto percorre o anel (como o detalhe da órbita na foto)
      if (alvo === ESTADOS.pensando && !calmo) {
        const a = t / 500;
        cx.save(); cx.translate(X + ox, Y + oy); cx.rotate(inclina);
        cx.fillStyle = "rgba(255,240,200,.95)";
        cx.beginPath(); cx.arc(Math.cos(a) * rx, Math.sin(a) * ry, M * .006, 0, Math.PI * 2); cx.fill();
        cx.restore();
      }
      requestAnimationFrame(desenhar);
    }

    function ajustar() {                       // nitidez em telas de alta densidade
      const r = cv.getBoundingClientRect(), d = Math.min(2, window.devicePixelRatio || 1);
      const lado = Math.round(Math.max(200, r.width) * d);
      if (lado && cv.width !== lado) { cv.width = lado; cv.height = lado; }
    }
    window.addEventListener("resize", ajustar); ajustar();
    requestAnimationFrame(desenhar);
    return { estado(nome) { alvo = ESTADOS[nome] || ESTADOS.espera; } };
  }
  window.GhostNucleo = { criar, ESTADOS };
})();

/* GHOST — o Olho: olho em pixel-art com emoções (adaptado do "Olho do Abismo" do Ivan).
   Preto e branco por padrão; vermelho só quando o Ghost está irritado/erro (cor = atenção).
   Mesma interface do Núcleo:  const o = GhostOlho.criar(canvas); o.estado("pensando"); o.humor() */
(() => {
  "use strict";
  const calmo = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // estados do Ghost -> emoções "piso" (o mouse soma por cima)
  const ESTADOS = {
    espera:   { rotulo: "Em espera" },
    ouvindo:  { rotulo: "Ouvindo",        curious: .75, olharCentro: true },
    pensando: { rotulo: "Pensando",       suspicion: .55, inquieto: true },
    falando:  { rotulo: "Falando",        curious: .25, fala: true },
    conversa: { rotulo: "Conversa ativa", curious: .35 },
    dormindo: { rotulo: "Dormindo",       dorme: true },
    erro:     { rotulo: "Erro",           anger: .9 },
  };

  function criar(cv, opcoes = {}) {
    const FPS = calmo ? 6 : (opcoes.fps || 30);
    const PW = 480, PH = 270, S = PW / 192;
    const EMBERS = 60, ASH = 60, WATCHERS = 7;
    const cinza = (pal, k = 1) => pal.map(c => { const v = Math.min(255, (c[0] * .3 + c[1] * .59 + c[2] * .11) * k); return [v, v, v]; });

    // ---------- paletas: cinza + vermelho de atenção ----------
    const BG = [[1, 1, 1], [4, 4, 4], [8, 8, 8], [13, 13, 13], [19, 19, 19]];
    const CRACK_R = [[48, 4, 6], [120, 14, 10], [210, 60, 20], [255, 150, 64]];
    const CRACK_G = [[30, 30, 30], [80, 80, 80], [165, 165, 165], [235, 235, 235]];
    const SK = cinza([[4,1,2],[9,3,4],[15,6,7],[23,10,11],[33,16,16],[45,23,22],[58,31,29],[74,41,37]], 1.25);
    const SC = cinza([[40,27,27],[58,41,39],[78,59,55],[98,79,72],[118,98,88],[136,116,104],[152,133,119],[166,149,134]], 1.3);
    const IR = cinza([[5,2,2],[13,4,4],[24,8,6],[38,12,9],[56,18,12],[78,26,15],[102,36,19],[128,50,25],[156,70,34],[182,96,48]], 1.5);
    const IRG_R = [[110, 18, 10], [190, 40, 18], [245, 70, 40], [255, 170, 124]];
    const IRG_G = [[90, 90, 90], [150, 150, 150], [210, 210, 210], [250, 250, 250]];
    const VEIN = [[150, 20, 26], [128, 40, 42], [126, 80, 78]];
    const WATER = cinza([[70,30,32],[104,52,52],[150,108,104]], 1.2);
    const CARUN = cinza([[86,36,40],[112,54,56],[134,72,72]], 1.2);
    const BLOOD = [[80, 0, 6], [124, 4, 12], [170, 28, 28]];
    const WAVE_R = [190, 18, 26], WAVE_G = [200, 200, 200];
    const BAYER = [[0,8,2,10],[12,4,14,6],[3,11,1,9],[15,7,13,5]];

    const ctx = cv.getContext("2d");
    const low = document.createElement("canvas"); low.width = PW; low.height = PH;
    const lctx = low.getContext("2d");
    const img = lctx.createImageData(PW, PH), d = img.data;
    let scale = 1, offX = 0, offY = 0;
    function ajustar() {
      const r = cv.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
      const w = Math.round(Math.max(200, r.width) * dpr), h = Math.round(Math.max(112, r.height || r.width * 9 / 16) * dpr);
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
      scale = Math.min(cv.width / PW, cv.height / PH);          // "contain": o olho inteiro sempre aparece
      offX = (cv.width - PW * scale) / 2; offY = (cv.height - PH * scale) / 2;
      ctx.imageSmoothingEnabled = false;
    }
    window.addEventListener("resize", ajustar); ajustar();

    // ---------- anatomia ----------
    const cx = PW / 2, cy = PH / 2;
    const HW = 64 * S, HH = 22 * S, IRIS_R = 23 * S, EYE_R = 58 * S, LINE = 1.3 * S, SKIN_W = 15 * S;
    const lidBase = x => { const t = (x - cx) / HW; return Math.abs(t) >= 1 ? -1 : HH * (1 - t * t); };
    const EX = { anger: 0, squint: 0, wide: 0, tired: 0, twitch: 0 };
    const lidTop = (base, open, gy, x) => {
      const t = (x - cx) / HW, inner = (1 - t) / 2;
      return -base + base * (gy * .22 + (1 - open) * 1.85 + EX.anger * (.12 + .42 * inner) + EX.squint * .28 + EX.tired * .45 - EX.wide * .22);
    };
    const lidBot = (base, gy) => base * (.85 + gy * .08 - EX.squint * .2 - EX.anger * .2 + EX.wide * .06 - EX.twitch);
    function skinOuter(x) {
      const tE = (x - cx) / (HW + SKIN_W * 1.1);
      if (Math.abs(tE) >= 1) return null;
      const shp = 1 - tE * tE;
      return [-(HH + SKIN_W) * Math.sqrt(shp), (HH * .85 + SKIN_W * .75) * Math.sqrt(shp), shp];
    }

    // ---------- ruído (semente fixa: o olho é sempre o mesmo) ----------
    let semente = 4242;
    const rnd = () => ((semente = (semente * 16807) % 2147483647) / 2147483647);
    function hash(x, y) { let h = (x * 374761393 + y * 668265263) | 0; h = (h ^ (h >>> 13)) * 1274126177 | 0; return ((h ^ (h >>> 16)) >>> 0) / 4294967295; }
    function vnoise(x, y) {
      const xi = Math.floor(x), yi = Math.floor(y), xf = x - xi, yf = y - yi;
      const u = xf * xf * (3 - 2 * xf), v = yf * yf * (3 - 2 * yf);
      const a = hash(xi, yi), b = hash(xi + 1, yi), c2 = hash(xi, yi + 1), e = hash(xi + 1, yi + 1);
      return a + (b - a) * u + (c2 - a) * v + (a - b - c2 + e) * u * v;
    }
    const tex = new Float32Array(PW * PH);
    for (let y = 0; y < PH; y++) for (let x = 0; x < PW; x++)
      tex[y * PW + x] = vnoise(x / 7, y / 7) * .55 + vnoise(x / 2.5, y / 2.5) * .3 + vnoise(x / 22, y / 22) * .15;

    // ---------- íris ----------
    const IA = 720, IQ = 64, irisB = new Float32Array(IA * IQ), collar = new Float32Array(IA);
    for (let a = 0; a < IA; a++) {
      const ang = a / IA * Math.PI * 2;
      collar[a] = .34 + Math.sin(ang * 11) * .025 + (vnoise(a / 18, 7) - .5) * .09;
      for (let qi = 0; qi < IQ; qi++) {
        const q = qi / (IQ - 1);
        const fib = Math.sin(ang * 96 + vnoise(a / 7, qi / 3) * 7) * .5 + .5;
        const fib2 = Math.sin(ang * 37 + vnoise(a / 15, qi / 6) * 4) * .5 + .5;
        const cr = vnoise(Math.cos(ang) * q * 15 + 40, Math.sin(ang) * q * 15 + 40);
        const furrow = Math.abs(Math.sin((q * 3.4 + (vnoise(a / 45, 3) - .5) * .25) * Math.PI));
        let B = (fib - .5) * 1.1 + (fib2 - .5) * .7;
        if (q > collar[a] + .04 && cr < .33) B -= (.33 - cr) * 9;
        if (q > .55 && furrow < .07) B -= .9;
        if (q < collar[a] - .03 && hash(a >> 3, qi >> 2) > .93) B += 1.3;
        irisB[a * IQ + qi] = B;
      }
    }

    // ---------- veias ----------
    const vein = new Float32Array(PW * PH).fill(9);
    function walk(x, y, ang, len, lvl, depth, thick) {
      for (let s = 0; s < len; s++) {
        for (let t = 0; t < thick; t++) {
          const xi = Math.round(x + (t ? Math.cos(ang + 1.57) : 0)), yi = Math.round(y + (t ? Math.sin(ang + 1.57) : 0));
          if (xi >= 0 && xi < PW && yi >= 0 && yi < PH) { const i = yi * PW + xi, lv = lvl + (s / len) * .4; if (lv < vein[i]) vein[i] = lv; }
        }
        ang += (rnd() - .5) * .55; x += Math.cos(ang); y += Math.sin(ang) * .6;
        if (depth < 3 && rnd() < .05) walk(x, y, ang + (rnd() < .5 ? -1 : 1), len * .45, lvl + .1, depth + 1, 1);
        if (s > len * .2) thick = 1;
      }
    }
    for (let v = 0; v < 22; v++) {
      const side = v % 2 ? 1 : -1;
      walk(cx + side * HW * (.8 + rnd() * .18), cy + (rnd() * 2 - 1) * 7 * S, (side > 0 ? Math.PI : 0) + (rnd() - .5) * .8, (12 + rnd() * 20) * S, .1 + rnd() * .8, 0, 2);
    }

    // ---------- rachaduras ----------
    const crack = new Float32Array(PW * PH), halo = new Float32Array(PW * PH);
    function crackWalk(x, y, ang, len, str, depth) {
      for (let s = 0; s < len; s++) {
        const xi = Math.round(x), yi = Math.round(y);
        if (xi < 1 || xi >= PW - 1 || yi < 1 || yi >= PH - 1) return;
        const v = str * (1 - (s / len) * .9), i = yi * PW + xi;
        if (v > crack[i]) crack[i] = v;
        for (let oy = -1; oy <= 1; oy++) for (let ox = -1; ox <= 1; ox++) { const j = (yi + oy) * PW + xi + ox; if (v * .5 > halo[j]) halo[j] = v * .5; }
        ang += (rnd() - .5) * .45; x += Math.cos(ang); y += Math.sin(ang);
        if (depth < 2 && rnd() < .03) crackWalk(x, y, ang + (rnd() < .5 ? -.8 : .8), len * .45, v * .8, depth + 1);
      }
    }
    for (let n = 0; n < 16; n++) {
      const a = (n / 16) * Math.PI * 2 + rnd() * .2;
      crackWalk(cx + Math.cos(a) * (HW + SKIN_W * 1.1 + 4), cy + Math.sin(a) * (HH + SKIN_W + 4),
        Math.atan2(Math.sin(a) * 1.8, Math.cos(a)) + (rnd() - .5) * .4, (20 + rnd() * 45) * S, .7 + rnd() * .3, 0);
    }

    // ---------- cílios ----------
    const upLashes = [], loLashes = [];
    for (let n = 0; n < 78; n++) {
      const t = -.95 + (n / 77) * 1.9 + (rnd() - .5) * .02, w = 1 - t * t;
      upLashes.push({ t, len: (2.2 + w * 4.2 + rnd() * 1.4) * S, curl: .4 + rnd() * .5, spread: t * .9 + (rnd() - .5) * .25 });
    }
    for (let n = 0; n < 30; n++) {
      const t = -.8 + (n / 29) * 1.6 + (rnd() - .5) * .03;
      loLashes.push({ t, len: (.8 + rnd() * 1.4) * S, spread: t * .7 + (rnd() - .5) * .3 });
    }

    // ---------- estado ----------
    let ext = ESTADOS.espera;
    let mouse = { x: cx, y: cy }, lastMove = -1e9, lastMoveT = 0;
    let thX = 0, thY = 0, tgX = 0, tgY = 0, wanderNext = 0, microT = 0, microX = 0, microY = 0;
    let openState = 1, sleeping = false, startleUntil = 0, blinkStart = -1, nextBlink = 2500;
    let pr = .42, flashT = -1e9, bloodshot = .2;
    let waves = [], embers = [], ash = [], tears = [], trail = [];
    let m = 0, glowAmt = 0, transT = -1e9, slitOn = false, RED = 0;
    let anger = 0, fear = 0, curious = 0, suspicion = 0;
    let speedS = 0, spInst = 0, hoverT = 0, nearT = 0, lastDist = 0, clicks = [];
    let trembleUntil = 0, twitchUntil = 0, nextTwitch = 0, mood = "calmo";
    let nextTear = 8000, glitchUntil = 0, nextGlitch = 15000 + Math.random() * 20000;
    const WANDER_MS = 2500;

    function spawnEmber(x, y, burst) {
      embers.push({ x: x ?? Math.random() * PW, y: y ?? PH + Math.random() * 10,
        vx: burst ? (Math.random() * 2 - 1) * 1.5 * S : (Math.random() - .5) * .1 * S,
        vy: burst ? ((Math.random() * 2 - 1) * 1.1 - .3) * S : -(Math.random() * .22 + .07) * S,
        ph: Math.random() * 6.28, burst: !!burst, life: burst ? 55 + Math.random() * 40 : Infinity });
    }
    for (let i = 0; i < EMBERS; i++) spawnEmber(Math.random() * PW, Math.random() * PH);
    for (let i = 0; i < ASH; i++) ash.push({ x: Math.random() * PW, y: Math.random() * PH, vy: (.07 + Math.random() * .14) * S, ph: Math.random() * 6.28, g: 36 + Math.random() * 44 });
    const watchers = [];
    for (let n = 0, tries = 0; n < WATCHERS && tries < 600; tries++) {
      const x = 14 + rnd() * (PW - 28), y = 10 + rnd() * (PH - 20);
      const ex = (x - cx) / (HW + SKIN_W * 1.1 + 16), ey = (y - cy) / (HH + SKIN_W + 14);
      if (ex * ex + ey * ey < 1 || watchers.some(w => Math.hypot(w.x - x, w.y - y) < 36)) continue;
      const sz = .55 + rnd() * .5;
      watchers.push({ x, y, mw: 6 * S * sz, mh: 2.2 * S * sz, open: 0, target: 0, next: rnd() * 8000, until: 0, px: 0, py: 0 });
      n++;
    }

    // ---------- mouse (só em cima do olho) ----------
    const posicao = e => { const r = cv.getBoundingClientRect(), k = cv.width / r.width;
      return [((e.clientX - r.left) * k - offX) / scale, ((e.clientY - r.top) * k - offY) / scale]; };
    cv.addEventListener("mousemove", e => {
      const now = performance.now(), [nx, ny] = posicao(e);
      spInst = Math.hypot(nx - mouse.x, ny - mouse.y) / S / Math.max(now - lastMoveT, 1);
      if (sleeping && !ext.dorme) { sleeping = false; startleUntil = now + 1000; fear = 1; anger = Math.min(anger + .25, 1); waves.push({ t0: now }); glitchUntil = now + 220; }
      mouse.x = nx; mouse.y = ny; lastMove = now; lastMoveT = now;
    });
    cv.addEventListener("mouseleave", () => { lastMove = -1e9; });
    cv.addEventListener("mousedown", () => {
      const now = performance.now();
      flashT = now; clicks = clicks.filter(t => now - t < 2500); clicks.push(now);
      const onIris = ((mouse.x - (cx + Math.sin(thX) * EYE_R)) / IRIS_R) ** 2 + ((mouse.y - (cy + Math.sin(thY) * EYE_R * .85)) / IRIS_R) ** 2 < 1;
      anger = Math.min(anger + (onIris ? .38 : .16) + (clicks.length - 1) * .08, 1);
      curious = 0; blinkStart = now + 60; waves.push({ t0: now }); glitchUntil = now + 150;
      for (let i = 0; i < 40; i++) spawnEmber(cx + Math.sin(thX) * EYE_R, cy + Math.sin(thY) * EYE_R * .85, true);
      for (const w of watchers) { w.target = 0; w.until = now + 1500 + Math.random() * 1500; }
    });

    function setPx(i, col) { d[i] = col[0]; d[i + 1] = col[1]; d[i + 2] = col[2]; d[i + 3] = 255; }
    function mix(a, b, t) { return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t]; }
    const pick = (pal, v) => pal[v < 0 ? 0 : v > pal.length - 1 ? pal.length - 1 : Math.floor(v)];
    const clamp = (v, a, b) => v < a ? a : v > b ? b : v;

    function render(now) {
      const idle = now - lastMove, startle = now < startleUntil, mouseOn = idle < WANDER_MS;
      sleeping = !!ext.dorme;
      // ---------- emoções: mouse + estado do Ghost ----------
      speedS += ((now - lastMoveT < 80 ? spInst : 0) - speedS) * .2;
      const irxE = cx + Math.sin(thX) * EYE_R, iryE = cy + Math.sin(thY) * EYE_R * .85;
      const distI = Math.hypot(mouse.x - irxE, mouse.y - iryE) / S;
      const approach = (lastDist - distI) / 33; lastDist = distI;
      const over = mouseOn && distI < 23, near = mouseOn && distI < 70 && !over;
      hoverT = over ? hoverT + 33 : 0;
      nearT = near && speedS < .6 ? nearT + 33 : Math.max(0, nearT - 66);
      if (mouseOn && speedS > 1.1) anger += (speedS - 1.1) * .012;
      if (over) { suspicion += .03; if (hoverT > 1200) anger += .012; }
      if (near && speedS < .6) { if (nearT < 2500) curious += .03; else suspicion += .015; }
      if (mouseOn && approach > .9 && distI < 90 && anger < .5) fear = Math.min(fear + .5, 1);
      const calmFactor = (!mouseOn || (speedS < .4 && !over)) ? 1 : 0;
      anger -= calmFactor * .0045 + (mouseOn ? 0 : .003);
      fear -= .03; curious -= near ? .004 : .02; suspicion -= over || nearT > 2500 ? 0 : .012;
      anger = clamp(Math.max(anger, ext.anger || 0), 0, 1); fear = clamp(fear, 0, 1);
      curious = clamp(Math.max(curious, ext.curious || 0), 0, 1); suspicion = clamp(Math.max(suspicion, ext.suspicion || 0), 0, 1);
      if (anger > .35) curious = 0;

      if (!slitOn && anger > .5 && !sleeping) {
        slitOn = true; transT = now; trembleUntil = now + 900; bloodshot = Math.min(bloodshot + .45, 1.2);
        waves.push({ t0: now }); glitchUntil = now + 160; nextTear = now + 150;
        for (let i = 0; i < 30; i++) spawnEmber(irxE, iryE, true);
      } else if (slitOn && (anger < .22 || sleeping)) { slitOn = false; transT = now; blinkStart = now + 250; }
      if (anger > .4 && now > nextTwitch) { twitchUntil = now + 350 + Math.random() * 300; nextTwitch = now + 1500 + Math.random() * 3000 * (1.4 - anger); }

      EX.anger += (anger - EX.anger) * .15;
      EX.squint += ((suspicion * .8 + (over ? .3 : 0)) * (1 - anger * .5) - EX.squint) * .12;
      EX.wide += (Math.max(fear, curious * .45) - EX.wide) * .3;
      EX.tired += (0 - EX.tired) * .05;
      EX.twitch = now < twitchUntil ? Math.sin(now * .09) * .035 * anger : 0;
      mood = sleeping ? "dormindo" : fear > .5 ? "assustado" : slitOn ? (anger > .75 ? "furioso" : "irritado")
        : suspicion > .4 ? "desconfiado" : curious > .4 ? "curioso" : "calmo";
      // vermelho = atenção: só aparece com raiva, transformação ou erro
      RED += (clamp(anger * 1.4 + glowAmt * .8 - .15, 0, 1) - RED) * .08;
      const CRK = CRACK_G.map((g, k) => mix(g, CRACK_R[k], RED)), IRG = IRG_G.map((g, k) => mix(g, IRG_R[k], RED)), WAVE = mix(WAVE_G, WAVE_R, RED);

      const bsT = .12 + anger * .95 + fear * .1;
      bloodshot += (bsT - bloodshot) * (bsT > bloodshot ? .25 : .03);

      // ---------- olhar ----------
      const fala = ext.fala && !calmo ? Math.max(0, Math.sin(now / 110) * .5 + Math.sin(now / 47) * .5) : 0;
      if (mouseOn) {
        let gx = (mouse.x - cx) / (75 * S), gy = (mouse.y - cy) / (55 * S);
        const mm = Math.hypot(gx, gy); if (mm > 1) { gx /= mm; gy /= mm; }
        tgX = gx; tgY = gy;
      } else if (ext.olharCentro) { tgX = 0; tgY = 0; }               // ouvindo: olha para você
      else if (now > wanderNext) {
        tgX = (Math.random() * 2 - 1) * .8; tgY = (Math.random() * 2 - 1) * .6;
        wanderNext = now + (ext.inquieto ? 350 + Math.random() * 700 : 1200 + Math.random() * 2800);   // pensando: olhos correndo
      }
      if (now > microT) { microX = (Math.random() - .5) * .025; microY = (Math.random() - .5) * .02; microT = now + 300 + Math.random() * 700; }
      const sp = startle || fear > .5 ? .55 : anger > .5 ? .6 : ext.inquieto ? .4 : suspicion > .4 ? .14 : .32;
      const trem = (now < trembleUntil ? .03 : 0) + (anger > .7 ? (anger - .7) * .05 : 0);
      thX += ((tgX * .6 + microX) - thX) * sp + (Math.random() - .5) * trem;
      thY += ((tgY * .42 + microY) - thY) * sp + (Math.random() - .5) * trem;
      const gyN = thY / .42;
      const irx = cx + Math.sin(thX) * EYE_R, iry = cy + Math.sin(thY) * EYE_R * .85;
      const ax = IRIS_R * Math.cos(thX), ay = IRIS_R * Math.cos(thY);

      openState += ((sleeping ? .05 : 1) - openState) * (sleeping ? .02 : .12);
      let blink = 1;
      if (!sleeping && blinkStart < 0 && now > nextBlink) blinkStart = now;
      if (blinkStart >= 0 && now >= blinkStart) {
        const p = (now - blinkStart) / 230;
        if (p >= 1) { blinkStart = -1; nextBlink = now + 3000 + Math.random() * 5000; } else blink = 1 - Math.sin(Math.PI * p);
      }
      const open = openState * blink;

      const focus = mouseOn ? Math.min(Math.hypot(mouse.x - irx, mouse.y - iry) / (60 * S), 1) : 1;
      let prT = .36 + focus * .08 + fear * .24 + curious * .08 - suspicion * .07;
      if (startle) prT = .6;
      const fl = (now - flashT) / 2600;
      if (fl < 1) prT = Math.min(prT, .17 + fl * fl * .25);
      prT += Math.sin(now * .0011) * .012 + Math.sin(now * .0029) * .007 + fala * .06;
      pr += (prT - pr) * (prT < pr ? .25 : .035);
      const flash = fl < .06 ? 1 - fl / .06 : 0;

      const mPrev = m;
      m += ((slitOn ? 1 : 0) - m) * (slitOn ? .09 : .04);
      glowAmt += (Math.min(Math.abs(m - mPrev) * 14, .7) - glowAmt) * .25;
      const hbP = Math.pow(Math.max(0, Math.sin(now * .0042)), 10);
      const prD = pr + hbP * .03;
      const pWx = prD * (1 - m * (.7 + anger * .1)), pH = Math.min(prD + (.88 - prD) * m, .9);
      const hlx = irx - ax * .32 - (irx - cx) * .22, hly = iry - ay * .1 - (iry - cy) * .22;
      const hb = hbP + Math.pow(Math.max(0, Math.sin(now * .0042 - .5)), 14) * .6 + fala * .8;
      const breath = .5 + .5 * Math.sin(now * .0007);
      waves = waves.filter(w => now - w.t0 < 1100);
      const crackGlow = .1 + hb * .45 + anger * .45 + (sleeping ? .1 : 0) + glowAmt * .9 + m * .15;
      const CR2 = (34 * S) ** 2;

      for (let y = 0; y < PH; y++) {
        const dy = y + .5 - cy;
        for (let x = 0; x < PW; x++) {
          const i = (y * PW + x) * 4, pi = y * PW + x;
          const b = BAYER[y & 3][x & 3] / 16 - .5, tx_ = tex[pi], base = lidBase(x + .5);
          let region = 0, dTop = 0, dBot = 0, topY = 0, botY = 0;
          if (base > -.5) {
            topY = lidTop(base, open, gyN, x + .5); botY = lidBot(base, gyN);
            dTop = dy - topY; dBot = botY - dy;
            if (dTop > 0 && dBot > 0) region = 3; else if (dTop > -LINE && dBot > -LINE) region = 2;
          }
          if (region === 2) {
            if (dy > (topY + botY) / 2) { const mm = -dBot / LINE; setPx(i, mm < .3 ? WATER[2] : mm < .7 ? WATER[1] : WATER[0]); }
            else setPx(i, [2, 2, 2]);
            continue;
          }
          if (region === 0) {
            const so = skinOuter(x + .5);
            if (so && dy > so[0] && dy < so[1]) {
              const bb = base > 0 ? base : 0, tT = base > 0 ? topY : 0, tB = base > 0 ? botY : 0;
              let v, fo;
              if (base <= 0) {
                const ends = Math.abs(dy) / (so[1] - so[0]) * 2;
                v = 3 - ends * 1.2;
                fo = clamp(Math.min((dy - so[0]) / (SKIN_W * .55), (so[1] - dy) / (SKIN_W * .5)), 0, 1);
              } else if (dy < (tT + tB) / 2) {
                const creaseY = -bb - 6 * S - (gyN < 0 ? -gyN * 2 * S : 0) + EX.anger * 3 * S + EX.squint * 1.5 * S - EX.wide * 2 * S;
                if (dy > creaseY) {
                  const t = clamp((dy - creaseY) / Math.max(tT - creaseY, .1), 0, 1);
                  v = 3 + Math.sin(t * Math.PI) * 1.8 - (t > .8 ? (t - .8) * 8 : 0) - (t < .12 ? (.12 - t) * 6 : 0);
                } else { const dd = (creaseY - dy) / S; v = dd < 1.2 ? 2 + dd * .4 : 2.5 + Math.min((dd - 1.2) / 6, 1) * .9; }
                fo = clamp((dy - so[0]) / (SKIN_W * .55), 0, 1);
              } else {
                const dd = (dy - tB) / S;
                v = dd < 3.2 ? 4.4 - dd * .2 : dd < 7 ? 1.9 + Math.abs(dd - 5.1) * .35 : 3.3;
                fo = clamp((so[1] - dy) / (SKIN_W * .5), 0, 1);
              }
              fo *= Math.min(so[2] * 3, 1);
              v += (tx_ - .5) * 1.2 + b * .7;
              if (vnoise(x / 9, y / 1.3) > .82) v -= .5;
              v = v * fo + flash * 2;
              let sc = pick(SK, v);
              if (glowAmt + hb > .05) sc = mix(sc, mix([120, 120, 120], [130, 30, 16], RED), Math.min((glowAmt * .35 + hb * .07) * fo, .5));
              setPx(i, sc);
              continue;
            }
            // fundo: abismo com rachaduras de luz (brancas; vermelhas com raiva)
            const de = Math.hypot((x - cx) / PW, (y - cy) / PH);
            const fog = vnoise(x / 46 + now * .00005, y / 46 - now * .00002) * .22;
            const v = de * 2.4 - hb * .1 - anger * .08 - fog + (tx_ - .5) * .25 + breath * .15 + b * .3 - flash * .5;
            let col = BG[v < .22 ? 4 : v < .4 ? 3 : v < .6 ? 2 : v < .9 ? 1 : 0];
            const cr = crack[pi];
            let g = crackGlow;
            if (mouseOn && (cr > 0 || halo[pi] > 0)) { const mdx = x - mouse.x, mdy = y - mouse.y, m2 = mdx * mdx + mdy * mdy; if (m2 < CR2) g += (1 - m2 / CR2) * .9; }
            if (cr > 0) { const e = cr * g + b * .15; col = e > .12 ? (e > .85 ? CRK[3] : e > .55 ? CRK[2] : e > .3 ? CRK[1] : CRK[0]) : mix(col, CRK[0], e * 5); }
            else if (halo[pi] > 0) col = mix(col, CRK[0], Math.min(halo[pi] * g * .8, .6));
            const dpx = Math.hypot(x - cx, (y - cy) * 1.6);
            for (const w of waves) {
              const age = (now - w.t0) / 1100, r = age * 140 * S, dd = Math.abs(dpx - r);
              if (dd < 1.6 * S) col = mix(col, WAVE, (1 - age) * (dd < .8 * S ? 1 : .45));
              else if (dd < 5 * S && dpx < r) col = mix(col, WAVE, (1 - age) * .1);
            }
            setPx(i, col);
            continue;
          }
          // ---------- dentro do olho ----------
          const lidSh = dTop < 7 * S ? (1 - dTop / (7 * S)) ** 1.5 : 0;
          const u = (x + .5 - irx) / ax, vv = (y + .5 - iry) / ay, r = Math.hypot(u, vv);
          const hdx = (x + .5 - hlx) / S, hdy = (y + .5 - hly) / S, h2 = hdx * hdx / 4.2 + hdy * hdy / 2.6;
          if (r < .98 && lidSh < .85) {
            if (h2 < 1) { setPx(i, h2 < .45 ? [240, 240, 240] : [190, 190, 190]); continue; }
            if (h2 < 1.9 && b > .15) { setPx(i, [140, 140, 140]); continue; }
          }
          if (r < 1) {
            const au = Math.abs(u), av = Math.abs(vv);
            if (av < pH) { const wv = pWx * Math.pow(1 - (av / pH) ** 2, .5 + .5 * m); if (au < wv) { setPx(i, [1, 1, 1]); continue; } }
            const ca = u / (r || 1), sa = vv / (r || 1);
            const rb = Math.min(1 / Math.sqrt((ca / Math.max(pWx, .01)) ** 2 + (sa / pH) ** 2), .95);
            const q = clamp((r - rb) / (1 - rb), 0, 1), rimD = r - rb;
            const ai = Math.floor(((Math.atan2(vv, u) / (Math.PI * 2) + 1) % 1) * IA) % IA;
            const B = irisB[ai * IQ + Math.min(Math.floor(q * (IQ - 1)), IQ - 1)], cz = collar[ai];
            let v = rimD < .035 ? 1.2 : q < cz ? 6.1 - q * 2.2 : 4.9 - (q - cz) * 1.8;
            if (Math.abs(q - cz) < .03) v += .8;
            v += B;
            if (q > .84) v -= ((q - .84) / .16) ** 1.4 * 4.5;
            v += (u * .35 + vv * .55) * 1.1 - lidSh * 4.5 - (vv < -.3 ? (-vv - .3) * 1.6 : 0) + anger * .5 + flash * 2 + b * .75 + hb * .6;
            let col = pick(IR, v);
            const gq = Math.pow(1 - q, 1.3);
            let ge = glowAmt * gq * 1.2 + hb * .25 * gq * gq + m * anger * .3 * gq * gq;
            const wq = (now - transT) / 750;
            if (wq < 1 && Math.abs(q - wq) < .06) ge += (1 - wq) * .9;
            ge -= lidSh * 1.3;
            if (ge > .15) col = mix(col, pick(IRG, ge * 3 + b * .6), Math.min(ge, .9));
            const rg = (glowAmt * 1.2 + m * anger * .5 + hb * .2) * (1 - lidSh);
            if (rimD < .03 && rg > .2) col = pick(IRG, Math.min(rg * 3, 3));
            else if (rimD < .06 && rg > .2) col = mix(col, pick(IRG, Math.min(rg * 2, 2)), .6);
            setPx(i, col);
            continue;
          }
          const vl = vein[pi], lat = Math.abs(x + .5 - cx) / HW;
          if (vl < bloodshot && r > 1.08) { const st = bloodshot - vl; if (st > .05 || b > 0) { setPx(i, VEIN[st > .25 ? 0 : st > .1 ? 1 : 2]); continue; } }
          const lx = (x + .5 - (cx - HW * .95)) / S, ly = (dy - .4 * S) / S, cvv = (lx / 3.6) ** 2 + (ly / 2.2) ** 2;
          if (cvv < 1) { setPx(i, pick(CARUN, 2.6 - cvv * 2.4 + b)); continue; }
          if (cvv < 2.2 && lx > 0) { setPx(i, mix(pick(SC, 3 + b), CARUN[0], .5)); continue; }
          let v = 6.7 - lat * lat * 3.6 - lidSh * 5.5 - Math.max(0, dy / HH) * 1.2;
          if (dBot < 3 * S) v -= (1 - dBot / (3 * S)) * 1.6;
          if (dBot < .7 * S && lat < .7) v += 1.2;
          if (r < 1.14) v -= (1 - (r - 1) / .14) * 2.2;
          v += (tx_ - .5) * .7 + b * .75 + flash * 2;
          let col = pick(SC, v);
          if (anger > .2) col = mix(col, [138, 58, 54], Math.min((anger - .2) * .75, .55));
          const sg = (glowAmt * .5 + hb * .07 + m * .06) * Math.max(0, 1 - (r - 1) / .75) * (1 - lidSh);
          if (sg > .01) col = mix(col, mix([200, 200, 200], [196, 64, 30], RED), Math.min(sg, .6));
          setPx(i, col);
        }
      }

      // ---------- vigias ----------
      for (const w of watchers) {
        const md = Math.hypot(mouse.x - w.x, mouse.y - w.y);
        if (now > w.until) {
          if (sleeping) w.target = 1;
          else if (now > w.next) { w.target = w.target > .5 ? 0 : 1; w.next = now + (w.target ? 2500 + Math.random() * 4000 : 4000 + Math.random() * 9000); }
        }
        if (mouseOn && md < 26 * S) { w.target = 0; w.until = now + 2500; }
        w.open += (w.target - w.open) * (w.target ? .07 : .3);
        if (w.open < .03) continue;
        const lx = mouseOn ? mouse.x : irx, ly = mouseOn ? mouse.y : iry, la = Math.atan2(ly - w.y, lx - w.x);
        w.px += (Math.cos(la) * w.mw * .4 - w.px) * .25; w.py += (Math.sin(la) * w.mh * .3 - w.py) * .25;
        for (let y = Math.max(0, Math.floor(w.y - w.mh - 2)); y <= Math.min(PH - 1, Math.ceil(w.y + w.mh + 2)); y++) {
          for (let x = Math.max(0, Math.floor(w.x - w.mw - 1)); x <= Math.min(PW - 1, Math.ceil(w.x + w.mw + 1)); x++) {
            const tt = (x + .5 - w.x) / w.mw; if (Math.abs(tt) >= 1) continue;
            const bs = w.mh * (1 - tt * tt), dyy = y + .5 - w.y, top = -bs + (1 - w.open) * bs * 1.8, bot = bs * .8, i = (y * PW + x) * 4;
            if (dyy > top && dyy < bot) {
              const rr = Math.hypot(x + .5 - w.x - w.px, (y + .5 - w.y - w.py)) / (w.mh * 1.15), shade = dyy - top < 1.2;
              if (rr < .4) setPx(i, [1, 1, 1]);
              else if (rr < 1) setPx(i, shade ? IR[2] : IR[(x + y) & 1 ? 5 : 4]);
              else setPx(i, shade ? SC[0] : SC[(x + y) & 1 ? 2 : 3]);
            } else if (dyy > top - 1.2 && dyy < bot + 1.2) setPx(i, [2, 2, 2]);
          }
        }
      }

      // ---------- lágrimas de sangue: só quando irritado ----------
      if (!sleeping && anger > .3 && now > nextTear && open > .6) {
        const side = Math.random() < .5 ? -1 : 1, tx0 = cx + side * HW * (.15 + Math.random() * .5);
        tears.push({ x: tx0, y: cy + lidBot(lidBase(tx0), gyN) + LINE + 1, vy: .05 * S, falling: false, size: 1 + Math.random() * .8 });
        nextTear = now + (9000 + Math.random() * 9000) * (1 - anger * .75);
      }
      for (let n = tears.length - 1; n >= 0; n--) {
        const t = tears[n], so = skinOuter(t.x);
        if (!t.falling && (!so || t.y > cy + so[1])) t.falling = true;
        t.vy = t.falling ? t.vy + .04 * S : Math.min(t.vy + .002 * S, .11 * S);
        t.y += t.vy;
        trail.push({ x: Math.round(t.x + Math.sin(t.y * .15) * .6), y: Math.round(t.y), life: t.falling ? 22 : 170 });
        if (t.y > PH + 4) tears.splice(n, 1);
      }
      for (let n = trail.length - 1; n >= 0; n--) {
        const p = trail[n];
        if (--p.life <= 0) { trail.splice(n, 1); continue; }
        if (p.x >= 0 && p.x < PW && p.y >= 0 && p.y < PH) setPx((p.y * PW + p.x) * 4, BLOOD[p.life > 110 ? 1 : 0]);
      }
      for (const t of tears) {
        const px = Math.round(t.x), py = Math.round(t.y);
        for (let yy = -1; yy <= Math.round(t.size + 1); yy++) for (let xx = -1; xx <= 1; xx++) {
          if (Math.abs(xx) + Math.max(0, -yy) > t.size + .5) continue;
          const X = px + xx, Y = py + yy;
          if (X >= 0 && X < PW && Y >= 0 && Y < PH) setPx((Y * PW + X) * 4, xx === -1 && yy === 0 ? BLOOD[2] : BLOOD[1]);
        }
      }
      lctx.putImageData(img, 0, 0);

      // ---------- cílios ----------
      const up = open > .35 ? 1 : -1;
      for (const L of upLashes) {
        const lx = cx + L.t * HW * .98, base = lidBase(lx);
        if (base <= .5) continue;
        const ty = cy + lidTop(base, open, gyN, lx) - LINE * .6;
        for (let j = 0; j <= L.len; j++) {
          const f = j / L.len;
          lctx.fillStyle = f < .5 ? "rgb(2,2,2)" : "rgba(8,8,8,0.85)";
          lctx.fillRect(Math.round(lx + L.spread * j * .75 + L.spread * f * f * L.curl * 3 * S), Math.round(ty - up * j * (1 - f * f * L.curl * .55)),
            j < L.len * .25 && Math.abs(L.t) < .6 ? 2 : 1, 1);
        }
      }
      lctx.fillStyle = "rgba(12,12,12,0.75)";
      for (const L of loLashes) {
        const lx = cx + L.t * HW, base = lidBase(lx);
        if (base <= .5) continue;
        const by = cy + lidBot(base, gyN) + LINE;
        for (let j = 1; j <= L.len; j++) lctx.fillRect(Math.round(lx + L.spread * j * .8), Math.round(by + j), 1, 1);
      }
      // ---------- cinzas e faíscas (brancas; vermelhas com raiva) ----------
      for (const p of ash) {
        p.y += p.vy; p.x += Math.sin(now * .0008 + p.ph) * .12 * S;
        if (p.y > PH + 2) { p.y = -2; p.x = Math.random() * PW; }
        lctx.fillStyle = `rgba(${p.g},${p.g},${p.g},0.5)`; lctx.fillRect(Math.round(p.x), Math.round(p.y), 1, 1);
      }
      const R2 = (14 * S) ** 2, quente = mix([235, 235, 235], [255, 150, 64], RED), frio = mix([150, 150, 150], [200, 36, 24], RED);
      for (let n = embers.length - 1; n >= 0; n--) {
        const p = embers[n], ex = p.x - mouse.x, ey = p.y - mouse.y, e2 = ex * ex + ey * ey;
        if (mouseOn && e2 < R2 && e2 > .01) { const f = (R2 - e2) / R2 * .35 * S / Math.sqrt(e2); p.vx += ex * f; p.vy += ey * f; }
        p.x += p.vx + Math.sin(now * .001 + p.ph) * .05 * S; p.y += p.vy;
        if (p.burst) { p.vx *= .94; p.vy = p.vy * .94 - .01 * S; p.life--; } else { p.vx *= .96; p.vy += (-.14 * S - p.vy) * .02; }
        if (p.life <= 0) { embers.splice(n, 1); continue; }
        if (p.y < -3 || p.x < -3 || p.x > PW + 3) {
          if (p.burst) { embers.splice(n, 1); continue; }
          p.x = Math.random() * PW; p.y = PH + 2; p.vx = (Math.random() - .5) * .1 * S;
        }
        const fl2 = .5 + .5 * Math.sin(now * .006 + p.ph * 3), al = p.burst ? Math.min(p.life / 40, 1) : .2 + fl2 * .45, c = fl2 > .6 ? quente : frio;
        lctx.fillStyle = `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${al})`; lctx.fillRect(Math.round(p.x), Math.round(p.y), 1, 1);
      }

      // ---------- saída: tremor + glitch ----------
      if (!calmo && now > nextGlitch) { glitchUntil = now + 120 + Math.random() * 180; nextGlitch = now + 18000 + Math.random() * 25000; }
      let shake = 0;
      for (const w of waves) shake = Math.max(shake, 1 - (now - w.t0) / 300);
      const sx = shake > 0 ? (Math.random() * 2 - 1) * shake * 2 * scale : 0, sy = shake > 0 ? (Math.random() * 2 - 1) * shake * 2 * scale : 0;
      ctx.fillStyle = "#000"; ctx.fillRect(0, 0, cv.width, cv.height);
      if (now < glitchUntil) {
        let yy = 0;
        while (yy < PH) {
          const h = 2 + Math.floor(Math.random() * 14), shift = Math.random() < .35 ? (Math.random() * 2 - 1) * 10 * scale : 0;
          ctx.drawImage(low, 0, yy, PW, h, offX + sx + shift, offY + sy + yy * scale, PW * scale, h * scale);
          yy += h;
        }
        ctx.fillStyle = `rgba(${RED > .3 ? "150,0,18" : "255,255,255"},0.08)`; ctx.fillRect(0, 0, cv.width, cv.height);
      } else ctx.drawImage(low, offX + sx, offY + sy, PW * scale, PH * scale);
      const tint = (glowAmt * .08 + hb * .02) * RED;
      if (tint > .004) { ctx.fillStyle = `rgba(170,20,10,${tint})`; ctx.fillRect(0, 0, cv.width, cv.height); }
    }

    let last = 0;
    function loop(now) {
      requestAnimationFrame(loop);
      if (now - last < 1000 / FPS || !cv.offsetParent) return;      // aba escondida = não gasta CPU
      last = now; render(now);
    }
    requestAnimationFrame(loop);
    return { estado(nome) { ext = ESTADOS[nome] || ESTADOS.espera; }, humor: () => mood };
  }
  window.GhostOlho = { criar, ESTADOS };
})();
