/* Vérification Playwright de l'assistant sur les deux pages générées (aucune installation : `playwright` et Chromium
   préinstallés). Usage : NODE_PATH=$(npm root -g) node frstrat/assistant/verif_playwright.js [dossier des captures]
   Contrôles : chargement direct et dans un iframe srcdoc sandbox="allow-scripts" ; ouverture, question, réponse en mode
   intégré ; sélection + pastille ; mode Pointer (sans déclencher l'action) ; Échap ; mode IA simulé (streaming, outils,
   historique, un seul membre de window.claude lu) ; refus not_granted ; aucune erreur console ; captures 1280x800 et iPhone 13. */
const { chromium, devices } = require('playwright');
const fs = require('fs');
const path = require('path');

const RACINE = path.resolve(__dirname, '..', '..');
const SORTIE = process.argv[2] || '/tmp/claude-0/s/295771012736/scratchpad/assistant';
fs.mkdirSync(SORTIE, { recursive: true });
const PAGES = {
  strat: { fichier: path.join(RACINE, 'results/fr/strat/tableau.html'), section: 'multicritere',
    kpi: '#chiffres > div', selection: ['#v-multicritere .intro', 'PROMETHEE'], attendSel: /PROMETHEE II/i, navLien: 'previsions', questionLocale: 'Que veut dire MASE ?', attendLocale: /MASE/ },
  collecte: { fichier: path.join(RACINE, 'results/fr/collecte/tableau.html'), section: 'vue-ensemble',
    kpi: '#chiffres > div', selection: ['#chiffres > div:nth-child(3) dt', 'SIREN'], attendSel: /SIREN/i, navLien: 'aides', questionLocale: 'Que veut dire reprise ?', attendLocale: /reprise/i },
};
const echecs = [];
function verifie(cond, msg) { if (!cond) { echecs.push(msg); console.log('  ECHEC : ' + msg); } else console.log('  ok : ' + msg); }
const attends = ms => new Promise(r => setTimeout(r, ms));

async function nouvellePage(navigateur, options, initScript) {
  const ctx = await navigateur.newContext(options);
  const page = await ctx.newPage();
  const erreurs = [];
  page.on('pageerror', e => erreurs.push('pageerror : ' + e.message));
  page.on('console', m => { if (m.type() === 'error') erreurs.push('console : ' + m.text()); });
  await page.route(/fonts\.(googleapis|gstatic)\.com/, r => r.fulfill({ status: 200, contentType: 'text/css', body: '' }));
  await page.route(/^https?:\/\/(?!fonts\.)/, r => { erreurs.push('requête réseau : ' + r.request().url()); r.abort(); });
  if (initScript) await page.addInitScript(initScript);
  return { ctx, page, erreurs };
}
async function ouvrirDirect(page, fichier) { await page.goto('file://' + fichier); await page.waitForSelector('#assistant-racine .as-fab'); }
async function ouvrirIframe(page, fichier) {
  const html = fs.readFileSync(fichier, 'utf-8');
  await page.setContent('<!DOCTYPE html><body style="margin:0"><iframe id="f" sandbox="allow-scripts" style="width:100vw;height:100vh;border:0"></iframe></body>');
  await page.evaluate(h => { document.getElementById('f').srcdoc = h; }, html);
  const fr = page.frames().find(f => f !== page.mainFrame());
  await fr.waitForSelector('#assistant-racine .as-fab', { timeout: 60000 });
  return fr;
}
async function aller(cible, id) { await cible.evaluate(r => { const a = document.querySelector('#nav a[data-route="' + r + '"]'); a.click(); }, id); await attends(250); }
async function dernierBot(cible) { return cible.evaluate(() => { const m = document.querySelectorAll('.as-bot'); return m.length ? m[m.length - 1].innerText : ''; }); }

async function scenario(cible, page, nom, cfg, photo) {
  console.log('--- ' + nom);
  await cible.click('.as-fab');
  await cible.waitForSelector('.as-panneau', { state: 'visible' });
  verifie(await cible.getAttribute('.as-fab', 'aria-expanded') === 'true', nom + ' : panneau ouvert, aria-expanded');
  verifie(/Mode explication intégré \(sans IA\)/.test(await cible.innerText('.as-bandeau')), nom + ' : bandeau du mode intégré');
  await cible.fill('#assistant-question', cfg.questionLocale);
  await cible.press('#assistant-question', 'Enter');
  await attends(300);
  verifie(cfg.attendLocale.test(await dernierBot(cible)), nom + ' : réponse locale à « ' + cfg.questionLocale + ' »');
  await cible.fill('#assistant-question', 'recette de la tarte aux pommes');
  await cible.press('#assistant-question', 'Enter'); await attends(200);
  verifie(/Je ne sais pas/.test(await dernierBot(cible)), nom + ' : question hors sujet, réponse honnête');
  /* Échap */
  await cible.focus('#assistant-question');
  await page.keyboard.press('Escape'); await attends(150);
  verifie(await cible.isHidden('.as-panneau'), nom + ' : Échap ferme le panneau');
  verifie(await cible.evaluate(() => document.activeElement.classList.contains('as-fab')), nom + ' : le focus revient sur le bouton');
  /* sélection de texte */
  await aller(cible, cfg.section);
  await cible.evaluate(([sel, mot]) => {
    const e = document.querySelector(sel); const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
    let n; while ((n = w.nextNode())) { const i = n.textContent.indexOf(mot); if (i >= 0) { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + mot.length); const s = getSelection(); s.removeAllRanges(); s.addRange(r); return; } }
    throw new Error('texte introuvable : ' + mot);
  }, cfg.selection);
  await cible.waitForSelector('.as-pastille', { state: 'visible', timeout: 3000 });
  verifie(true, nom + ' : la pastille « Expliquer » apparaît');
  await cible.click('.as-pastille'); await attends(300);
  verifie(await cible.isVisible('.as-panneau'), nom + ' : la pastille ouvre le panneau');
  verifie(cfg.attendSel.test(await dernierBot(cible)), nom + ' : explication de la sélection (' + cfg.selection[1] + ')');
  /* mode Pointer */
  await aller(cible, 'vue-ensemble');
  const avant = await cible.evaluate(() => document.querySelector('#nav a[aria-current="page"]').getAttribute('data-route'));
  await cible.click('.as-panneau button:has-text("Pointer")');
  verifie(await cible.isVisible('.as-pointer-bandeau'), nom + ' : mode Pointer actif');
  await cible.click('#nav a[data-route="' + cfg.navLien + '"]', { force: true });
  await attends(200);
  const apres = await cible.evaluate(() => document.querySelector('#nav a[aria-current="page"]').getAttribute('data-route'));
  verifie(avant === apres, nom + ' : le clic en mode Pointer ne déclenche pas l\'action (section ' + avant + ' conservée)');
  verifie(await cible.isVisible('.as-panneau') && (await dernierBot(cible)).length > 20, nom + ' : explication du lien pointé');
  await cible.click('.as-panneau button:has-text("Pointer")');
  await cible.click(cfg.kpi + ' >> nth=0', { force: true }); await attends(300);
  verifie(!(await cible.isVisible('.as-pointer-bandeau')), nom + ' : le mode Pointer se termine après le clic');
  const t = await dernierBot(cible);
  verifie(t.length > 40, nom + ' : explication de la carte KPI : ' + t.slice(0, 90).replace(/\n/g, ' '));
  await cible.click('.as-panneau button:has-text("Pointer")');
  await page.keyboard.press('Escape'); await attends(100);
  verifie(!(await cible.isVisible('.as-pointer-bandeau')), nom + ' : Échap annule le mode Pointer');
  if (photo) await page.screenshot({ path: path.join(SORTIE, photo) });
}

const FAUX_SAMPLE = (mode) => `(() => {
  const acces = new Set(); const appels = []; window.__appels = appels; window.__acces = acces;
  const fake = async (input, opts) => {
    appels.push({ input, opts: { cache: opts.cache, tier: opts.modelTier, outils: (opts.tools || []).map(t => t.name), signal: !!opts.signal } });
    window.__outils = opts.tools || [];
    if (${JSON.stringify(mode)} === 'refus') throw { code: 'not_granted', message: 'refus' };
    opts.onText({ text: 'Voici ', delta: 'Voici ' });
    await new Promise(r => setTimeout(r, 700));
    const t = 'Voici une réponse **simulée** [[section:vue-ensemble]]\\n\\n- point un\\n- point deux';
    opts.onText({ text: t, delta: t.slice(6) });
    return { text: t, truncated: false };
  };
  fake.limits = async () => ({ maxPromptBytes: 262144, tools: { maxCount: 8 } });
  window.claude = new Proxy({ use: async n => { await new Promise(r => setTimeout(r, 150)); return n === 'sample' ? fake : null; } },
    { get(c, k) { acces.add(String(k)); return c[k]; }, has(c, k) { acces.add('has:' + String(k)); return k in c; }, ownKeys(c) { acces.add('ownKeys'); return Reflect.ownKeys(c); } });
})();`;

async function scenarioIA(navigateur, nom, cfg, photo) {
  console.log('--- ' + nom + ' (mode IA simulé)');
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } }, FAUX_SAMPLE('ok'));
  await ouvrirDirect(page, cfg.fichier);
  await page.click('.as-fab');
  await page.waitForFunction(() => /Mode IA/.test(document.querySelector('.as-mode').textContent), null, { timeout: 5000 });
  verifie(true, nom + ' : bascule en mode IA quand `sample` est disponible');
  await page.fill('#assistant-question', 'Que veut dire robuste ?');
  await page.press('#assistant-question', 'Enter');
  await attends(350);
  const partiel = await dernierBot(page);
  verifie(/Voici/.test(partiel) && !/simulée/.test(partiel), nom + ' : streaming (texte partiel affiché : « ' + partiel.replace(/\n/g, ' ').slice(0, 40) + ' »)');
  await page.waitForFunction(() => /simulée/.test(([...document.querySelectorAll('.as-bot')].pop() || {}).innerText || ''), null, { timeout: 5000 });
  await attends(200);
  const final = await dernierBot(page);
  verifie(/Réponse générée par IA, à vérifier/.test(final), nom + ' : mention « Réponse générée par IA, à vérifier »');
  verifie(await page.evaluate(() => !!document.querySelector('.as-bot li') && !!document.querySelector('.as-bot strong')), nom + ' : rendu Markdown (gras, liste) sans HTML injecté');
  verifie(await page.evaluate(() => [...document.querySelectorAll('.as-actions button, .as-bot button')].some(b => /Vue d.ensemble/.test(b.textContent))), nom + ' : [[section:id]] devient un bouton');
  const c = await page.evaluate(() => window.__appels);
  verifie(c.length === 1 && c[0].opts.cache === false && c[0].opts.signal, nom + ' : un appel, cache:false, signal d\'annulation');
  verifie(c[0].opts.outils.join(',') === 'chercher_glossaire,lire_section,lire_fiche,lister_priorites', nom + ' : quatre outils page : ' + c[0].opts.outils.join(', '));
  verifie(Array.isArray(c[0].input) && c[0].input[0].role === 'user' && /assistant de la plateforme/.test(c[0].input[0].content) && /jamais de chiffre/.test(c[0].input[0].content), nom + ' : prompt sans mémoire, règles en tête');
  const dernier = c[0].input[c[0].input.length - 1];
  verifie(dernier.role === 'user' && /Question : Que veut dire robuste \?/.test(dernier.content) && /Glossaire pertinent/.test(dernier.content), nom + ' : contexte + question (glossaire pertinent inclus)');
  verifie(dernier.content.length < 14000, nom + ' : contexte borné (' + dernier.content.length + ' caractères)');
  await page.fill('#assistant-question', 'Et pour la fiabilité ?'); await page.press('#assistant-question', 'Enter');
  await page.waitForFunction(() => window.__appels.length === 2 && !document.querySelector('.as-form button[hidden]:not(.as-envoi)') , null, { timeout: 5000 });
  await page.waitForFunction(() => !document.querySelector('.as-envoi').hidden, null, { timeout: 5000 });
  const c2 = await page.evaluate(() => window.__appels[1].input.map(m => m.role).join(','));
  verifie(c2 === 'user,user,assistant,user', nom + ' : historique renvoyé en messages (' + c2 + ')');
  const out = await page.evaluate(async () => {
    const T = {}; window.__outils.forEach(t => { T[t.name] = t; });
    const g = await T.chercher_glossaire.execute({ requete: 'MASE' }, {});
    const s = await T.lire_section.execute({ id: Object.keys(window.__outils).length ? document.querySelector('section.vue').id.replace('v-', '') : '' }, {});
    let err = ''; try { await T.lire_section.execute({ id: 'nimporte' }, {}); } catch (e) { err = e.message; }
    const pr = await T.lister_priorites.execute({}, {});
    return { g: g.length, s: !!s.titre, err: /inconnue/.test(err), pr: Array.isArray(pr) };
  });
  verifie(out.g >= 1 && out.s && out.err && out.pr, nom + ' : les outils renvoient de petites données (' + JSON.stringify(out) + ')');
  const acces = await page.evaluate(() => [...window.__acces]);
  verifie(acces.every(k => k === 'use'), nom + ' : seul `window.claude.use` est lu (' + acces.join(',') + ')');
  if (photo) await page.screenshot({ path: path.join(SORTIE, photo) });
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
  /* refus */
  const r = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } }, FAUX_SAMPLE('refus'));
  await ouvrirDirect(r.page, cfg.fichier);
  await r.page.click('.as-fab');
  await r.page.waitForFunction(() => /Mode IA/.test(document.querySelector('.as-mode').textContent), null, { timeout: 5000 });
  await r.page.fill('#assistant-question', cfg.questionLocale); await r.page.press('#assistant-question', 'Enter');
  await r.page.waitForFunction(() => /Mode intégré/.test(document.querySelector('.as-mode').textContent), null, { timeout: 5000 });
  await attends(300);
  verifie(cfg.attendLocale.test(await dernierBot(r.page)), nom + ' : not_granted, bascule en mode intégré avec réponse locale');
  await r.page.fill('#assistant-question', cfg.questionLocale); await r.page.press('#assistant-question', 'Enter'); await attends(300);
  verifie((await r.page.evaluate(() => window.__appels.length)) === 1, nom + ' : aucune relance de l\'IA après not_granted');
  verifie(r.erreurs.length === 0, nom + ' : aucune erreur console après refus (' + r.erreurs.join(' | ') + ')');
  await r.ctx.close();
}

/* Section « Opportunités ouvertes » et cartes de la vue d'ensemble (Strat-Fr) : route, filtres, badges, liens https, KPI. */
const CAPTURES = process.argv[3] || '/tmp/claude-0/s/295771012736/scratchpad/ameliorations';
async function verifierOpportunites(navigateur) {
  console.log('--- strat : Opportunités ouvertes');
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } });
  await ouvrirDirect(page, PAGES.strat.fichier);
  const nav = await page.evaluate(() => [...document.querySelectorAll('#nav a')].map(a => a.getAttribute('data-route')));
  verifie(nav[0] === 'vue-ensemble' && nav[1] === 'opportunites', 'opportunités : placée juste après la vue d\'ensemble (' + nav.slice(0, 3).join(', ') + ')');
  await page.screenshot({ path: path.join(CAPTURES, 'vue-ensemble-1280x800.png') });
  const kpi = await page.evaluate(() => [...document.querySelectorAll('#chiffres > div')].map(d => d.querySelector('dt').textContent));
  verifie(kpi.includes('Appels ouverts pertinents') && kpi.includes('Hors cible entreprises'), 'vue d\'ensemble : cartes « Appels ouverts pertinents » et « Hors cible entreprises » (' + kpi.join(' | ') + ')');
  await page.click('#chiffres a[href="#opportunites"]'); await attends(300);
  verifie(await page.evaluate(() => !document.getElementById('v-opportunites').hidden && document.querySelector('#nav a[aria-current="page"]').getAttribute('data-route') === 'opportunites'), 'la carte KPI pointe vers la section Opportunités');
  const n = await page.evaluate(() => document.querySelectorAll('#opp-liste .opp').length);
  verifie(n > 0, 'opportunités : ' + n + ' cartes affichées');
  const liens = await page.evaluate(() => [...document.querySelectorAll('#opp-liste .opp a.off')].map(a => a.getAttribute('href')));
  verifie(liens.length > 0 && liens.every(u => /^https:\/\//.test(u)), 'opportunités : liens officiels en https seulement (' + liens.length + ')');
  verifie(await page.evaluate(() => [...document.querySelectorAll('#opp-liste .opp a.off')].every(a => /noopener/.test(a.rel) && a.target === '_blank')), 'opportunités : liens externes noopener');
  const tri = await page.evaluate(() => [...document.querySelectorAll('#opp-liste .opp')].map(c => (c.querySelectorAll('.dt p')[2] || {}).textContent || ''));
  verifie(tri.length > 1, 'opportunités : dates de clôture affichées (' + tri[0] + ')');
  await page.screenshot({ path: path.join(CAPTURES, 'opportunites-1280x800.png') });
  const avant = n;
  await page.fill('#opp-q', 'zzzzintrouvable'); await attends(200);
  verifie(await page.evaluate(() => /Aucun appel ne correspond/.test(document.getElementById('opp-liste').innerText)), 'opportunités : état vide du filtre texte');
  await page.fill('#opp-q', ''); await attends(150);
  const regs = await page.evaluate(() => [...document.querySelectorAll('#opp-reg option')].map(o => o.value).filter(Boolean));
  if (regs.length) { await page.selectOption('#opp-reg', regs[0]); await attends(150); }
  const fams = await page.evaluate(() => [...document.querySelectorAll('#opp-fam option')].map(o => o.value).filter(Boolean));
  if (fams.length) { await page.selectOption('#opp-fam', fams[0]); await attends(150); }
  verifie(await page.evaluate(() => document.querySelectorAll('#opp-liste .opp').length) <= avant, 'opportunités : les filtres région et famille fonctionnent');
  verifie(await page.evaluate(() => /appels? sur \d+/.test(document.getElementById('opp-compte').textContent)), 'opportunités : compteur');
  await page.selectOption('#opp-reg', ''); await page.selectOption('#opp-fam', ''); await attends(100);
  await page.click('#nav a[data-route="multicritere"]'); await attends(300);
  verifie(await page.evaluate(() => /Hors cible entreprises/.test(document.getElementById('mcda-corps').innerText) && !!document.querySelector('#mcda-corps .hc-liste')), 'multicritère : liste « Hors cible entreprises »');
  await page.screenshot({ path: path.join(CAPTURES, 'multicritere-1280x800.png'), fullPage: false });
  verifie(erreurs.length === 0, 'opportunités : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Fiche d'un dispositif (ouverte par clic, via aller()), noyau stable, palier et « quoi de neuf » (Strat-Fr), direct et dans un iframe. */
async function verifierFiche(navigateur, enIframe) {
  const nom = 'fiche dispositif' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  verifie(await cible.evaluate(() => !document.getElementById('bande-nouv').hidden && /Quoi de neuf cette semaine/.test(document.getElementById('t-nouv').textContent)), nom + ' : section « Quoi de neuf » en vue d\'ensemble');
  const txtNouv = await cible.innerText('#nouv-corps');
  verifie(/Première semaine suivie : les changements apparaîtront à partir de la prochaine collecte|Comparaison de la version/.test(txtNouv), nom + ' : contenu de « Quoi de neuf » (' + txtNouv.slice(0, 60).replace(/\n/g, ' ') + ')');
  verifie(await cible.evaluate(() => /pas la règle « robuste »/.test(document.getElementById('noyau-corps').innerText)), nom + ' : rappel « noyau stable ≠ règle top 10 »');
  const nLiens = await cible.evaluate(() => document.querySelectorAll('#noyau-corps a.lien-disp').length);
  verifie(nLiens > 0, nom + ' : noms de dispositifs cliquables dans le noyau stable (' + nLiens + ')');
  const nom1 = await cible.evaluate(() => document.querySelector('#noyau-corps a.lien-disp').textContent);
  await cible.click('#noyau-corps a.lien-disp >> nth=0'); await attends(400);
  verifie(await cible.evaluate(() => !document.getElementById('v-dispositif').hidden), nom + ' : la fiche s\'ouvre au clic');
  verifie(await cible.evaluate(n => document.getElementById('t-fiche').textContent === n && document.activeElement.id === 't-fiche', nom1), nom + ' : titre de la fiche = nom cliqué, focus sur le titre');
  const f = await cible.innerText('#fiche-corps');
  verifie(/Historique et prévisions/.test(f) && /Pertinence pour les entreprises/.test(f) && /Classement multicritère/.test(f) && /Opportunités ouvertes liées/.test(f) && /Justification/.test(f), nom + ' : cinq blocs présents');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(f), nom + ' : mention obligatoire des prévisions');
  verifie(await cible.evaluate(() => { const s = document.querySelector('#fiche-corps svg.graph-fiche'); return !!s && s.getAttribute('role') === 'img' && !!s.querySelector('title') && !!s.querySelector('desc') && !!document.querySelector('#fiche-corps table caption'); }), nom + ' : graphique SVG accessible (titre, description) et tableau de données');
  verifie(await cible.evaluate(() => /palier [ABC]/.test(document.getElementById('fiche-corps').innerText) && /Top 20/.test(document.getElementById('fiche-corps').innerText)), nom + ' : palier et probabilités top 10/20/40');
  await page.screenshot({ path: path.join(CAPTURES, 'fiche-dispositif' + (enIframe ? '-iframe' : '') + '.png'), fullPage: !enIframe });
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres affiché');
  await cible.click('#fiche-corps button.retour'); await attends(300);
  verifie(await cible.evaluate(() => document.getElementById('v-dispositif').hidden && document.getElementById('v-vue-ensemble').hidden === false), nom + ' : « Retour » ramène à la vue d\'origine');
  /* depuis le classement et les prévisions */
  await cible.evaluate(() => document.querySelector('#nav a[data-route="multicritere"]').click()); await attends(300);
  verifie(await cible.evaluate(() => /Palier/.test(document.querySelector('#mcda-corps thead').innerText) && document.querySelectorAll('#mcda-corps tbody a.lien-disp').length > 0), nom + ' : colonne « Palier » et noms cliquables dans Multicritère');
  await cible.click('#mcda-corps tbody a.lien-disp >> nth=1'); await attends(300);
  verifie(await cible.evaluate(() => !document.getElementById('v-dispositif').hidden), nom + ' : ouverture depuis le classement');
  await cible.click('#fiche-corps button.retour'); await attends(250);
  verifie(await cible.evaluate(() => !document.getElementById('v-multicritere').hidden), nom + ' : retour au classement');
  await cible.evaluate(() => document.querySelector('#nav a[data-route="previsions"]').click()); await attends(300);
  await cible.click('#prev-liste a.lien-disp >> nth=0'); await attends(300);
  verifie(await cible.evaluate(() => !document.getElementById('v-dispositif').hidden), nom + ' : ouverture depuis les prévisions');
  await cible.click('#fiche-corps button.retour'); await attends(250);
  await cible.evaluate(() => document.querySelector('#nav a[data-route="feuille-de-route"]').click()); await attends(300);
  await cible.click('#feu-corps a.lien-disp >> nth=0'); await attends(300);
  verifie(await cible.evaluate(() => !document.getElementById('v-dispositif').hidden), nom + ' : ouverture depuis la feuille de route');
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Causalité (étude, HF-109) : section visible, mention, filtres. */
async function verifierCausalite(navigateur, enIframe) {
  const nom = 'causalité' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  await aller(cible, 'causalite');
  verifie(await cible.isVisible('#v-causalite'), nom + ' : section visible par le menu');
  const txt = await cible.innerText('#causal-corps');
  verifie(/antériorité prédictive/i.test(await cible.innerText('#causal-resume')), nom + ' : phrase de résumé en tête');
  verifie(/Une antériorité prédictive n'est pas une preuve de cause\./.test(txt), nom + ' : rappel « pas une preuve de cause »');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(txt), nom + ' : mention obligatoire');
  const n = await cible.evaluate(() => document.querySelectorAll('#tab-causal tbody tr').length);
  await cible.click('#v-causalite .bascule button:has-text("B : priorités")'); await attends(200);
  const nB = await cible.evaluate(() => document.querySelectorAll('#tab-causal tbody tr').length);
  verifie(n > nB && nB === 2, nom + ' : filtre par étude (' + n + ' tests, ' + nB + ' en étude B)');
  await cible.click('#v-causalite .bascule button:has-text("Toutes")'); await attends(200);
  await cible.click('#v-causalite .bascule[aria-label="Filtrer par verdict"] button >> nth=1'); await attends(200);
  verifie(await cible.evaluate(() => { const l = document.querySelectorAll('#tab-causal tbody tr'); return l.length > 0 && new Set([...l].map(r => r.lastChild.textContent)).size === 1; }), nom + ' : filtre par verdict');
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres');
  await page.screenshot({ path: path.join(CAPTURES, 'causalite' + (enIframe ? '-iframe' : '') + '.png') });
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Stabilité du classement (HF-110) : section visible par le menu, synthèse, mentions, tableau, lien vers une fiche. */
async function verifierStabilite(navigateur, enIframe) {
  const nom = 'stabilité' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  await aller(cible, 'stabilite');
  verifie(await cible.isVisible('#v-stabilite'), nom + ' : section visible par le menu');
  verifie(/dispositifs sur 10 restent dans le top 10.*C2/.test(await cible.innerText('#stab-resume')), nom + ' : phrase de synthèse en tête');
  const txt = await cible.innerText('#stab-corps');
  verifie(/Variante proposée, non appliquée au classement publié\./.test(txt), nom + ' : variante signalée non appliquée');
  verifie(/pas forcément plus juste/.test(txt), nom + ' : rappel « pas forcément plus juste »');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(txt), nom + ' : mention obligatoire');
  verifie(await cible.evaluate(() => document.querySelectorAll('#tab-stab tbody tr').length >= 10 && document.querySelectorAll('#tab-stab-paires tbody tr').length >= 2), nom + ' : tableaux des rangs et des paires');
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres');
  await page.screenshot({ path: path.join(CAPTURES, 'stabilite' + (enIframe ? '-iframe' : '') + '.png') });
  await cible.click('#tab-stab a.lien-disp >> nth=0'); await attends(300);
  verifie(await cible.evaluate(() => !document.getElementById('v-dispositif').hidden), nom + ' : ouverture d\'une fiche depuis le tableau');
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Ciblage par profil (HF-89) : sélection d'un profil, résultat, liens vers les fiches, profil insuffisant, classement, mention. */
async function verifierProfil(navigateur, enIframe) {
  const nom = 'profil' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  await aller(cible, 'profil');
  verifie(await cible.evaluate(() => !document.getElementById('v-profil').hidden && !!document.getElementById('profil-rang').querySelector('table')), nom + ' : section ouverte, classement des profils présent');
  verifie(await cible.evaluate(() => /Choisissez au moins une dimension/.test(document.getElementById('profil-res').innerText)), nom + ' : invite à choisir une dimension');
  await cible.selectOption('#pf-cat', 'PME'); await cible.selectOption('#pf-sec', 'C'); await cible.selectOption('#pf-reg', '53'); await attends(250);
  const syn = await cible.innerText('#pf-synth');
  verifie(/^Pour une PME du secteur « Industrie manufacturière » dans la région Bretagne en 2027 : \d+ dispositifs? cibles? accessibles?/.test(syn), nom + ' : phrase de synthèse (' + syn.slice(0, 90) + ')');
  const txt = await cible.innerText('#profil-res');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(txt), nom + ' : mention obligatoire');
  verifie(/Volume d'aides attendu/.test(txt) && /Probabilité de hausse/.test(txt) && /Rang et palier du profil/.test(txt) && /Appels ouverts pertinents/.test(txt), nom + ' : volume, probabilité, rang, appels');
  verifie(await cible.evaluate(() => document.querySelectorAll('#tab-pf-disp tbody a.lien-disp').length > 0 && /Comment un dispositif est jugé accessible/.test(document.getElementById('pf-disp').innerText)), nom + ' : dispositifs cliquables et critère exposé');
  await page.screenshot({ path: path.join(CAPTURES, 'profil' + (enIframe ? '-iframe' : '') + '.png'), fullPage: !enIframe });
  const nom1 = await cible.evaluate(() => document.querySelector('#tab-pf-disp tbody a.lien-disp').textContent);
  await cible.click('#tab-pf-disp tbody a.lien-disp >> nth=0'); await attends(400);
  verifie(await cible.evaluate(n => !document.getElementById('v-dispositif').hidden && document.getElementById('t-fiche').textContent === n, nom1), nom + ' : le lien ouvre la fiche du dispositif');
  await cible.click('#fiche-corps button.retour'); await attends(300);
  verifie(await cible.evaluate(() => !document.getElementById('v-profil').hidden && document.getElementById('pf-cat').value === 'PME'), nom + ' : retour au profil, sélection conservée');
  await cible.selectOption('#pf-reg', ''); await cible.selectOption('#pf-cat', 'GE'); await cible.selectOption('#pf-sec', 'A'); await attends(250);
  verifie(await cible.evaluate(() => /Données insuffisantes/.test(document.getElementById('profil-res').innerText) && !/Volume d'aides attendu/.test(document.getElementById('profil-res').innerText)), nom + ' : profil sans données suffisantes, aucun chiffre');
  await cible.selectOption('#pf-cat', ''); await cible.selectOption('#pf-sec', ''); await attends(200);
  await cible.click('#v-profil .bascule button:has-text("2029")'); await attends(250);
  verifie(await cible.evaluate(() => /en 2029/.test(document.getElementById('profil-rang').innerText)), nom + ' : année 2029 appliquée au classement');
  await cible.click('#tab-pf-rang tbody button >> nth=0'); await attends(300);
  verifie(await cible.evaluate(() => /en 2029/.test(document.getElementById('pf-synth').textContent) && document.getElementById('pf-cat').value !== ''), nom + ' : « Voir » applique le profil du classement');
  /* Profils écartés (HF-90) : absents du classement, listés avec leur motif, consultables dans le sélecteur */
  verifie(await cible.evaluate(() => { const t = document.getElementById('tab-pf-rang'); return !!t && !/Administration publique/.test(t.innerText) && !/(^|\s)O × /.test(t.innerText); }), nom + ' : l\'administration publique (section O) est absente du classement des profils');
  verifie(await cible.evaluate(() => { const t = document.getElementById('tab-profils-ecartes-pf'); return !!t && /Administration publique × PME/.test(t.innerText) && /Section NAF exclue/.test(t.innerText) && /Aucun dispositif accessible/.test(t.innerText) && /Observations insuffisantes/.test(t.innerText) && /structures publiques/.test(t.innerText); }), nom + ' : liste « Profils écartés » avec les trois motifs');
  verifie(await cible.evaluate(() => !!document.querySelector('#profils-ecartes-pf button[data-csv]')), nom + ' : export CSV des profils écartés');
  await cible.click('#tab-profils-ecartes-pf tbody tr:has-text("Administration publique × PME") button'); await attends(350);
  verifie(await cible.evaluate(() => !document.getElementById('v-profil').hidden && document.getElementById('pf-sec').value === 'O' && document.getElementById('pf-cat').value === 'PME' && /Profil écarté du classement : section naf exclue/i.test((document.getElementById('pf-ecarte') || {}).innerText || '') && /approuvé par l'utilisateur le 20\/12\/2026/.test(document.getElementById('pf-ecarte').innerText)), nom + ' : le profil écarté reste consultable, motif affiché');
  await page.screenshot({ path: path.join(CAPTURES, 'profil-ecarte' + (enIframe ? '-iframe' : '') + '.png'), fullPage: !enIframe });
  await aller(cible, 'activites-clients'); await attends(300);
  verifie(await cible.evaluate(() => { const b = document.getElementById('v-activites-clients'); const prof = Array.from(b.querySelectorAll('.bloc')).find(x => /Profils de clients recommandés/.test(x.innerText)); return !!prof && !/Administration publique|(^|\s)O × /.test(prof.innerText) && !!document.getElementById('profils-ecartes-act'); }), nom + ' : activités et clients, profils recommandés sans section O, liste des profils écartés présente');
  await aller(cible, 'synthese'); await attends(300);
  verifie(await cible.evaluate(() => /profils? écartés? avant le classement/.test(document.getElementById('v-synthese').innerText) && !/Administration publique × /.test(document.getElementById('v-synthese').innerText.split('Profils clients à cibler')[1].split('Dispositifs à éviter')[0].split('profils écartés')[0])), nom + ' : synthèse, profils écartés signalés, section O absente de la tête');
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres');
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Vue France 2030 (HF-102) : crédits du programme 424, aides observées, prévisions et rang, mention, CSV, synthèse ; direct et iframe. */
async function verifierFrance2030(navigateur, enIframe) {
  const nom = 'France 2030' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  await aller(cible, 'france-2030'); await attends(300);
  const norm = t => t.replace(/\u202f|\u00a0/g, ' ');
  const txt = norm(await cible.innerText('#v-france-2030'));
  verifie(await cible.evaluate(() => !document.getElementById('v-france-2030').hidden), nom + ' : vue affichée par aller()');
  verifie(/Crédits du programme 424/.test(txt) && !!(await cible.$('#tab-f2030-credits')), nom + ' : crédits du programme 424');
  verifie(/Aides France 2030 opérées par l'ADEME/.test(txt) && /avances remboursables/.test(txt) && !!(await cible.$('#tab-f2030-aides')), nom + ' : aides observées, avances comptées à part');
  verifie(!!(await cible.$('#tab-f2030-prev')) && /rang|hors classement/i.test(txt), nom + ' : prévisions 2027-2029 et rang général');
  verifie(/Couverture partielle/.test(txt), nom + ' : couverture partielle signalée');
  verifie(/Feuille de route/.test(await cible.innerText('#tab-f2030-prev')) && /dispositif : |absent/.test(await cible.innerText('#tab-f2030-prev')), nom + ' : place dans la feuille de route par année');
  verifie(await cible.evaluate(() => { const n = document.getElementById('f2030-divergence'); const t = document.getElementById('tab-f2030-prev').innerText; return !/éviter/.test(t) || (!!n && /Deux signaux/.test(n.innerText) && /déjà approuvée/.test(n.innerText)); }), nom + ' : rang élevé et « à éviter » expliqués ensemble');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(txt), nom + ' : mention obligatoire');
  verifie((await cible.$$('#v-france-2030 button[data-csv]')).length >= 2, nom + ' : exports CSV');
  await aller(cible, 'synthese'); await attends(300);
  verifie(/France 2030/.test(await cible.innerText('#v-synthese')), nom + ' : encadré France 2030 dans la note de synthèse');
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres');
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  if (!enIframe) { await aller(cible, 'france-2030'); await attends(200); await page.screenshot({ path: path.join(CAPTURES, 'france-2030.png'), fullPage: true }); }
  await ctx.close();
}

/* Note de synthèse, impression (émulation print), exports CSV en direct et repli dans un iframe sandbox. */
async function verifierSynthese(navigateur) {
  const nom = 'synthèse';
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  let { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 }, acceptDownloads: true });
  await ouvrirDirect(page, PAGES.strat.fichier);
  await aller(page, 'synthese');
  const t = await page.innerText('#synth-corps');
  for (const m of ['Contexte et fiabilité', 'Priorités robustes et noyau stable', 'Profils clients à cibler en premier', 'Dispositifs à éviter', 'Signaux', 'Opportunités qui ferment sous 30 jours', 'Limites et éléments à valider'])
    verifie(t.includes(m), nom + ' : bloc « ' + m + ' »');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(t), nom + ' : mention obligatoire');
  verifie(await page.evaluate(() => document.querySelectorAll('#synth-corps .renvoi a').length >= 6), nom + ' : chaque bloc renvoie à sa section');
  await page.screenshot({ path: path.join(CAPTURES, 'synthese-ecran.png'), fullPage: true });
  await page.click('#synth-corps .renvoi a >> nth=0'); await attends(300);
  verifie(await page.evaluate(() => !document.getElementById('v-methode').hidden), nom + ' : le renvoi ouvre la section (aller)');
  await aller(page, 'synthese');
  /* impression */
  await page.emulateMedia({ media: 'print' });
  const pr = await page.evaluate(() => { const c = e => getComputedStyle(document.querySelector(e)); return { fond: c('body').backgroundColor, texte: c('body').color, nav: c('.barre').display, assist: c('#assistant-racine').display, btn: c('#synth-imprimer').display }; });
  verifie(pr.fond === 'rgb(255, 255, 255)' && pr.nav === 'none' && pr.assist === 'none' && pr.btn === 'none', nom + ' : print : fond clair, sans navigation, assistant ni boutons (' + JSON.stringify(pr) + ')');
  await page.screenshot({ path: path.join(CAPTURES, 'synthese-print.png'), fullPage: true });
  const pdf = await page.pdf({ format: 'A4', printBackground: false, preferCSSPageSize: true });
  const nPages = (pdf.toString('latin1').match(/\/Type\s*\/Page[^s]/g) || []).length;
  verifie(nPages >= 1 && nPages <= 2, nom + ' : impression sur ' + nPages + ' page(s) A4 (2 maximum)');
  fs.writeFileSync(path.join(CAPTURES, 'synthese.pdf'), pdf);
  for (const r of ['profil', 'multicritere', 'opportunites']) {
    await page.emulateMedia({ media: 'screen' }); await aller(page, r); await page.emulateMedia({ media: 'print' });
    const ok = await page.evaluate(() => getComputedStyle(document.body).backgroundColor === 'rgb(255, 255, 255)' && getComputedStyle(document.querySelector('.barre')).display === 'none');
    verifie(ok, nom + ' : print propre aussi sur ' + r);
    if (r === 'profil') await page.screenshot({ path: path.join(CAPTURES, 'profil-print.png'), fullPage: true });
  }
  await page.emulateMedia({ media: 'screen' });
  /* exports CSV */
  const exports = [['multicritere', '#mcda-corps button[data-csv]'], ['previsions', '#prev-corps button[data-csv]'], ['opportunites', '#opp-corps button[data-csv]'], ['profil', '#profil-rang button[data-csv]']];
  for (const [r, sel] of exports) {
    await aller(page, r);
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 5000 }), page.click(sel + ' >> nth=0')]);
    const f = path.join(CAPTURES, 'export-' + r + '.csv'); await dl.saveAs(f);
    const b = fs.readFileSync(f);
    const txt = b.toString('utf-8');
    verifie(b[0] === 0xEF && b[1] === 0xBB && b[2] === 0xBF && /;/.test(txt.split('\r\n')[0]) && /\.csv$/.test(dl.suggestedFilename()), nom + ' : export CSV ' + r + ' (' + dl.suggestedFilename() + ', BOM, séparateur « ; », ' + txt.split('\r\n').length + ' lignes)');
    verifie(!/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(txt), nom + ' : export ' + r + ' sans suite de neuf chiffres');
    if (r !== 'opportunites') verifie(/Prévision indicative/.test(txt) || /un score n'établit pas/.test(txt), nom + ' : export ' + r + ' avec la mention obligatoire');
  }
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
  /* iframe sandbox : repli sans erreur */
  ({ ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } }));
  const fr = await ouvrirIframe(page, PAGES.strat.fichier);
  await aller(fr, 'synthese');
  await fr.click('#synth-imprimer'); await attends(250);
  verifie(await fr.evaluate(() => /Impression indisponible dans ce cadre/.test((document.getElementById('repli') || {}).innerText || '')), nom + ' (iframe) : repli clair pour l\'impression');
  await fr.click('#repli button:has-text("Fermer")');
  await aller(fr, 'multicritere');
  await fr.click('#mcda-corps button[data-csv] >> nth=0'); await attends(250);
  verifie(await fr.evaluate(() => /Export CSV indisponible dans ce cadre/.test(document.getElementById('repli').innerText) && document.querySelector('#repli textarea').value.charCodeAt(0) === 0xFEFF), nom + ' (iframe) : repli CSV (texte à copier)');
  verifie(erreurs.length === 0, nom + ' (iframe) : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Signal « année en cours déjà au-dessus de la prévision » (HF-85) : compteur, filtre et marqueur dans Prévisions, encadré de la
   fiche ademe_decarbonation_industrie, bloc de l'expérience nowcast (HF-86) dans Méthode. Navigation par aller() uniquement. */
async function verifierDepassement(navigateur, enIframe) {
  const nom = 'dépassement année en cours' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  const n = await cible.evaluate(() => { const d = [].find.call(document.querySelectorAll('#chiffres > div'), x => /Prévisions déjà dépassées/.test(x.innerText)); const m = d && /^(\d+)\s*sur/.exec(d.querySelector('dd').innerText.replace(/[\u202f\u00a0]/g, ' ')); return m ? Number(m[1]) : 0; });
  verifie(n > 0, nom + ' : ' + n + ' dispositifs signalés (D.annee_en_cours)');
  verifie(await cible.evaluate(() => [].some.call(document.querySelectorAll('#chiffres > div'), d => /Prévisions déjà dépassées en 2026/.test(d.innerText) && /sur/.test(d.querySelector('dd').innerText))), nom + ' : compteur dans la vue d\'ensemble');
  await cible.click('#chiffres a.lien-voir:has-text("Voir la liste dans Prévisions")'); await attends(400);
  verifie(await cible.evaluate(() => !document.getElementById('v-previsions').hidden && document.getElementById('prev-dep').value === '1'), nom + ' : le lien du compteur ouvre Prévisions avec le filtre actif');
  const compte = await cible.innerText('#prev-compte');
  verifie(new RegExp('^' + n + ' dispositifs? en 2027').test(compte.replace(/\u202f|\u00a0/g, ' ')), nom + ' : le filtre ne garde que les dispositifs signalés (' + compte.slice(0, 40) + ')');
  verifie(await cible.evaluate(() => document.querySelectorAll('#prev-liste .badge.corail').length > 0 && /déjà dépassée en 2026/.test(document.getElementById('prev-liste').innerText)), nom + ' : marqueur « déjà dépassée en 2026 » sur les lignes');
  await page.screenshot({ path: path.join(CAPTURES, 'previsions-depassement' + (enIframe ? '-iframe' : '') + '.png'), fullPage: false });
  await cible.evaluate(() => { document.getElementById('prev-dep').value = ''; document.getElementById('prev-dep').dispatchEvent(new Event('change')); });
  await cible.fill('#prev-q', 'décarbonation'); await attends(200);
  await cible.click('#prev-liste a.lien-disp:has-text("décarbonation") >> nth=0'); await attends(400);
  verifie(await cible.evaluate(() => !document.getElementById('v-dispositif').hidden), nom + ' : fiche ouverte par clic depuis Prévisions');
  if (!(await cible.evaluate(() => !!document.querySelector('#fiche-corps .avert-annee') && /écarbonation/.test(document.getElementById('t-fiche').textContent)))) {
    await cible.evaluate(() => aller('previsions')); await attends(200);
    await cible.evaluate(() => aller('dispositif/ademe_decarbonation_industrie')); await attends(400);
  }
  const txt = await cible.innerText('#fiche-corps');
  const t = txt.replace(/\u202f|\u00a0/g, ' ');
  verifie(await cible.evaluate(() => !!document.querySelector('#fiche-corps .avert-annee[role="note"]')), nom + ' : encadré d\'avertissement dans la fiche ademe_decarbonation_industrie');
  verifie(/Prévision probablement sous-estimée/.test(t) && /Le montant déjà versé en 2026 \(8\d\d(,\d)? M€\) dépasse la prévision de l'année en cours \(.* M€\)/.test(t) && /la prévision est probablement sous-estimée\./.test(t), nom + ' : texte « Le montant déjà versé en 2026 (X) dépasse la prévision … » (' + (t.match(/Le montant déjà versé[^]*?sous-estimée\./) || [''])[0].slice(0, 200) + ')');
  verifie(/Données de la source arrêtées au \d+(er)? décembre 2026 \(9\d % de l'année couverte\)/.test(t), nom + ' : date de la dernière donnée et couverture affichées');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(t), nom + ' : mention obligatoire des prévisions');
  await page.screenshot({ path: path.join(CAPTURES, 'fiche-depassement' + (enIframe ? '-iframe' : '') + '.png'), fullPage: false });
  await cible.evaluate(() => aller('methode')); await attends(400);
  const m = (await cible.innerText('#meth-corps')).replace(/\u202f|\u00a0/g, ' ');
  verifie(/Expérience : prise en compte de l'année en cours \(nowcast\)/.test(m) && /BIAIS|biais/.test(m) && /retard de publication/i.test(m), nom + ' : bloc de l\'expérience nowcast dans Méthode (biais et retard documentés)');
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres affiché');
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Budget de l'État (PLF 2027) : carte de la vue d'ensemble, bloc de la fiche (rattaché, non rattaché), onglet Scénarios
   (indicateur approché, valeur brute et plafonnée, effet sur le classement), bloc crédits de Méthode. Navigation par aller(). */
async function verifierBudget(navigateur, enIframe) {
  const nom = 'budget de l\'État' + (enIframe ? ' (iframe)' : '');
  console.log('--- strat : ' + nom);
  fs.mkdirSync(CAPTURES, { recursive: true });
  const { ctx, page, erreurs } = await nouvellePage(navigateur, { viewport: { width: 1280, height: 900 } });
  let cible = page;
  if (enIframe) cible = await ouvrirIframe(page, PAGES.strat.fichier); else await ouvrirDirect(page, PAGES.strat.fichier);
  const norm = t => t.replace(/\u202f|\u00a0/g, ' ');
  verifie(await cible.evaluate(() => !document.getElementById('bande-plf').hidden), nom + ' : carte « PLF 2027 » visible dans la vue d\'ensemble');
  const carte = norm(await cible.innerText('#plf-corps'));
  verifie(/PLF 2027 déposé/.test(carte) && /Indicateur approché/.test(carte) && /subventions de l'État aux opérateurs/.test(carte) && /Programmes en hausse/.test(carte), nom + ' : étape et indicateur approché affichés');
  verifie(/Prévision indicative ; fiabilité mesurée : .* un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains\./.test(carte), nom + ' : mention obligatoire sous la carte');
  if (!enIframe) await page.screenshot({ path: path.join(CAPTURES, 'vue-ensemble-plf.png'), fullPage: false });
  await cible.evaluate(() => aller('dispositif/ademe_fonds_chaleur_reseaux')); await attends(400);
  const f = norm(await cible.innerText('#fiche-corps'));
  verifie(/Budget de l'État/.test(f) && /Programme budgétaire \(rattachement proposé\)/.test(f) && /181 Prévention des risques/.test(f), nom + ' : bloc « Budget de l\'État » de la fiche (programme 181)');
  verifie(/LFI 2026 → PLF 2027/.test(f) && /[+]10[,.]0 %|\+10,0 %/.test(f) && /PAP Opérateurs/.test(f) && /data\.economie\.gouv\.fr/.test(f), nom + ' : crédits LFI 2026 → PLF 2027, variation et source');
  verifie(/Les crédits n'établissent pas de lien de cause à effet/.test(f), nom + ' : mise en garde causale');
  if (!enIframe) await page.screenshot({ path: path.join(CAPTURES, 'fiche-budget.png'), fullPage: false });
  await cible.evaluate(() => aller('dispositif/fv_zfe_mobilites')); await attends(400);
  const g = norm(await cible.innerText('#fiche-corps'));
  verifie(/Programme budgétaire \(rattachement proposé\)/.test(g) && /380/.test(g) && /indisponible/.test(g) && /aucun effet/.test(g), nom + ' : programme 380 : variation indisponible, aucun effet');
  await cible.evaluate(() => aller('dispositif/cir')); await attends(400);
  verifie(!/Budget de l'État/.test(await cible.innerText('#fiche-corps')), nom + ' : pas de bloc budget pour un dispositif non rattaché (CIR)');
  await cible.evaluate(() => aller('scenarios')); await attends(300);
  await cible.click('#scen-corps button:has-text("PLF 2027")'); await attends(400);
  const sc = norm(await cible.innerText('#scen-corps'));
  verifie(/Indicateur approché : subventions de l'État aux opérateurs/.test(sc) && /PLAFONNÉE à ±30 %/.test(sc), nom + ' : scénario PLF 2027 : indicateur approché et plafond');
  verifie(/\+120(,\d)? %/.test(sc) && /\+30(,\d)? % \(plafonnée\)/.test(sc), nom + ' : valeur brute (+120 %) et valeur plafonnée (+30 %) affichées');
  verifie(/Le top 10 est inchangé|Top 10 : \d+ entrée/.test(sc) && /Noyau stable \(palier A\)/.test(sc), nom + ' : effet sur le top 10 et le noyau stable');
  verifie(/Prévision indicative ; fiabilité mesurée/.test(sc), nom + ' : mention obligatoire dans l\'onglet Scénarios');
  if (!enIframe) await page.screenshot({ path: path.join(CAPTURES, 'scenario-plf-2027.png'), fullPage: true });
  await cible.evaluate(() => aller('methode')); await attends(400);
  const m = norm(await cible.innerText('#meth-corps'));
  verifie(/Expérience : crédits budgétaires du programme rattaché/.test(m) && /Variante non publiée|Variante publiée/.test(m), nom + ' : bloc de l\'expérience crédits dans Méthode');
  verifie(await cible.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), nom + ' : aucun identifiant à 9 chiffres affiché');
  verifie(erreurs.length === 0, nom + ' : aucune erreur console / réseau (' + erreurs.join(' | ') + ')');
  await ctx.close();
}

/* Qualité des données (HF-92) : section de la collecte et bloc de la Méthode de la stratégie. */
async function verifierQualite(navigateur) {
  const norm = t => t.replace(/\u202f|\u00a0/g, ' ');
  console.log('--- collecte et strat : Qualité des données');
  fs.mkdirSync(CAPTURES, { recursive: true });
  let o = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } });
  await ouvrirDirect(o.page, PAGES.collecte.fichier);
  verifie(await o.page.evaluate(() => !!document.querySelector('#nav a[data-route="qualite"]')), 'collecte : route Qualité dans la navigation');
  await o.page.evaluate(() => aller('qualite')); await attends(400);
  verifie(await o.page.evaluate(() => !document.getElementById('v-qualite').hidden), 'collecte : section Qualité ouverte par aller()');
  const t = norm(await o.page.innerText('#v-qualite'));
  verifie(/vert|orange|rouge/.test(t) && /seuil/i.test(t), 'collecte : santé des sources et seuils affichés');
  verifie(await o.page.evaluate(() => document.querySelectorAll('#qualite-liste .sante').length > 5), 'collecte : un badge de santé par source');
  verifie(await o.page.evaluate(() => { const t = document.getElementById('qualite-nettoyage'); return !!t && t.querySelectorAll('table tr').length > 5; }), 'collecte : bilan du nettoyage par source (HF-94)');
  verifie(await o.page.evaluate(() => [...document.querySelectorAll('#qualite-liste .sante')].every(b => b.textContent.trim().length > 0)), 'collecte : badge lisible sans la couleur (texte présent)');
  verifie(/Subventions hors schéma SCDL/.test(t) && /Séries longues|INSEE séries longues/.test(t), 'collecte : sources scdl_hors_schema et séries longues présentes dans Qualité (HF-97, HF-98)');
  verifie(await o.page.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.getElementById('v-qualite').innerText)), 'collecte : aucun identifiant à 9 chiffres dans Qualité');
  await o.page.screenshot({ path: path.join(CAPTURES, 'qualite-collecte-1280x800.png'), fullPage: true });
  verifie(o.erreurs.length === 0, 'collecte qualité : aucune erreur console (' + o.erreurs.join(' | ') + ')');
  await o.ctx.close();
  o = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } });
  await ouvrirDirect(o.page, PAGES.strat.fichier);
  await o.page.evaluate(() => aller('methode')); await attends(400);
  const m = norm(await o.page.innerText('#meth-corps'));
  verifie(/Historique et origines de test/.test(m) && /Qualité des données/.test(m), 'strat : Méthode avec historique/origines et qualité des données');
  verifie(await o.page.evaluate(() => document.querySelectorAll('#meth-historique tbody tr').length >= 5), 'strat : tableau des origines (au moins 5 lignes)');
  verifie(await o.page.evaluate(() => { const e = document.getElementById('meth-nettoyage'); return !!e && /nettoyage/i.test(e.innerText) && !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(e.innerText); }), 'strat : bilan du nettoyage dans la Méthode (HF-94)');
  verifie(await o.page.evaluate(() => !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(document.body.innerText)), 'strat : aucun identifiant à 9 chiffres affiché');
  /* HF-97 : expérience « contexte économique long », variante non publiée, séries sans identifiant */
  verifie(await o.page.evaluate(() => { const e = document.getElementById('meth-contexte'); return !!e && /Expérience : contexte économique long/.test(e.innerText) && /ridge_contraint_relatif_contexte|contexte/i.test(e.innerText) && /MASE/.test(e.innerText); }), 'strat : bloc de l\'expérience contexte long dans la Méthode (HF-97)');
  verifie(await o.page.evaluate(() => { const e = document.getElementById('meth-contexte'); return !!e && /non publiée|publiée/i.test(e.innerText) && !/(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)/.test(e.innerText); }), 'strat : variante contexte non publiée, aucun identifiant de série affiché');
  /* HF-93 : origine 2021 marquée « exclue du choix du modèle (rupture FTS) », toujours affichée dans la table des origines */
  verifie(await o.page.evaluate(() => { const c = document.getElementById('orig-role-2021'); return !!c && /exclue du choix du modèle \(rupture FTS\)/.test(c.innerText) && c.parentElement.querySelector('th').innerText.trim() === '2021'; }), 'strat : origine 2021 affichée et marquée « exclue du choix du modèle (rupture FTS) »');
  verifie(await o.page.evaluate(() => { const c = document.getElementById('orig-role-2022'); return !!c && /retenue pour le choix du modèle/.test(c.innerText); }), 'strat : origine 2022 retenue pour le choix du modèle');
  /* Administration publique retirée de « Activités à prospecter » (décision utilisateur du 21/12/2026) */
  await o.page.evaluate(() => aller('feuille-de-route')); await attends(400);
  verifie(await o.page.evaluate(() => { const s = document.querySelector('#feu-corps section[aria-label="Activités à prospecter"]'); return !!s && /Administration publique retirée \(décision utilisateur du 21\/12\/2026\)/.test(s.innerText) && !/Administration publique(?! retirée)/.test(s.innerText) && s.querySelectorAll('li').length >= 5; }), 'strat : « Activités à prospecter » sans administration publique, avec la note de retrait');
  verifie(await o.page.evaluate(() => { const s = document.querySelector('#feu-corps section[aria-label="Activités à prospecter"]'); return /Enseignement|Santé humaine|Autres activités de services/.test(s.innerText); }), 'strat : sections P, Q, S toujours listées (non exclues)');
  await o.page.evaluate(() => aller('activites-clients')); await attends(400);
  verifie(await o.page.evaluate(() => /Administration publique retirée/.test(document.getElementById('act-corps').innerText)), 'strat : note de retrait aussi dans Activités et clients');
  await o.page.screenshot({ path: path.join(CAPTURES, 'methode-historique-qualite-1280x800.png'), fullPage: true });
  verifie(o.erreurs.length === 0, 'strat qualité : aucune erreur console (' + o.erreurs.join(' | ') + ')');
  await o.ctx.close();
}

(async () => {
  const navigateur = await chromium.launch();
  await verifierDepassement(navigateur, false);
  await verifierDepassement(navigateur, true);
  await verifierBudget(navigateur, false);
  await verifierBudget(navigateur, true);
  await verifierOpportunites(navigateur);
  await verifierQualite(navigateur);
  await verifierProfil(navigateur, false);
  await verifierProfil(navigateur, true);
  await verifierSynthese(navigateur);
  await verifierFrance2030(navigateur, false);
  await verifierFrance2030(navigateur, true);
  await verifierFiche(navigateur, false);
  await verifierFiche(navigateur, true);
  await verifierCausalite(navigateur, false);
  await verifierCausalite(navigateur, true);
  await verifierStabilite(navigateur, false);
  await verifierStabilite(navigateur, true);
  for (const nom of Object.keys(PAGES)) {
    const cfg = PAGES[nom];
    /* chargement direct, 1280 x 800 */
    let o = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } });
    await ouvrirDirect(o.page, cfg.fichier);
    await scenario(o.page, o.page, nom + ' direct', cfg, nom + '-bureau-1280x800.png');
    verifie(o.erreurs.length === 0, nom + ' direct : aucune erreur console (' + o.erreurs.join(' | ') + ')');
    await o.ctx.close();
    /* iframe sandbox */
    o = await nouvellePage(navigateur, { viewport: { width: 1280, height: 800 } });
    const fr = await ouvrirIframe(o.page, cfg.fichier);
    await scenario(fr, o.page, nom + ' iframe sandbox', cfg, null);
    verifie(o.erreurs.length === 0, nom + ' iframe : aucune erreur console (' + o.erreurs.join(' | ') + ')');
    await o.ctx.close();
    /* mobile */
    o = await nouvellePage(navigateur, devices['iPhone 13']);
    await ouvrirDirect(o.page, cfg.fichier);
    await o.page.click('.as-fab'); await o.page.waitForSelector('.as-panneau', { state: 'visible' });
    await o.page.fill('#assistant-question', cfg.questionLocale); await o.page.press('#assistant-question', 'Enter'); await attends(400);
    const boite = await o.page.evaluate(() => { const r = document.querySelector('.as-panneau').getBoundingClientRect(); return { b: r.bottom, h: r.height, w: r.width, vw: innerWidth, vh: innerHeight }; });
    verifie(Math.abs(boite.w - boite.vw) < 2 && boite.h > boite.vh * 0.6 && Math.abs(boite.b - boite.vh) < 2, nom + ' mobile : panneau en bas, pleine largeur (' + JSON.stringify(boite) + ')');
    await o.page.screenshot({ path: path.join(SORTIE, nom + '-mobile-iphone13.png') });
    await o.page.click('.as-panneau button:has-text("Pointer")'); await attends(100);
    verifie(await o.page.isVisible('.as-pointer-bandeau') && !(await o.page.isVisible('.as-panneau')), nom + ' mobile : Pointer replie le panneau pour voir la page');
    await o.page.tap(cfg.kpi + ' >> nth=0'); await attends(400);
    verifie(await o.page.isVisible('.as-panneau') && (await dernierBot(o.page)).length > 40, nom + ' mobile : un toucher explique la carte');
    verifie(o.erreurs.length === 0, nom + ' mobile : aucune erreur console (' + o.erreurs.join(' | ') + ')');
    await o.ctx.close();
    await scenarioIA(navigateur, nom, cfg, nom + '-ia-1280x800.png');
  }
  await navigateur.close();
  console.log(echecs.length ? '\n' + echecs.length + ' ECHEC(S)' : '\nTOUT EST OK');
  process.exit(echecs.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
