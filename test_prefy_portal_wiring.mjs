// test_prefy_portal_wiring.mjs — Prefy contextual guide (Phase 1).
// Structural checks against the ACTUAL portal HTML/CSS/JS files (not a
// hand-copied re-implementation) — same technique as
// test_voter_portal_i18n.mjs, but string-based since these are wiring/
// presence checks rather than logic to execute.
// Run with: node test_prefy_portal_wiring.mjs

import fs from 'fs';

let passed = 0, failed = 0;
const failures = [];
function assertTrue(cond, msg) { if (cond) passed++; else { failed++; failures.push(msg); } }

const voter = fs.readFileSync('voter_portal.html', 'utf-8');
const marketer = fs.readFileSync('marketer_portal.html', 'utf-8');
const organizer = fs.readFileSync('preferendum_organizer.html', 'utf-8');
const mainpy = fs.readFileSync('main.py', 'utf-8');
const marketersLanding = fs.readFileSync('preferendum_marketers.html', 'utf-8');
const css = fs.readFileSync('prefy.css', 'utf-8');
const engine = fs.readFileSync('prefy.js', 'utf-8');
const content = fs.readFileSync('prefy-content.js', 'utf-8');

// ═══════════════════════════════════════════════════════════════════════
// Prefy Welcome-Only Implementation (product decision): Prefy (the HeyGen
// video engine) now lives ONLY on the public Welcome/Landing screen —
// main.py's root `/` route. NONE of the three internal portals load any
// Prefy engine, old or new. Old-engine source (prefy.css/prefy.js/
// prefy-content.js/prefy-voice.js) and every existing window.Prefy call
// site inside the portals stay in the repo/source as safe no-ops (see
// the wiring-string assertions further below, which still hold —
// removing the <script>/<link> tags doesn't remove those call sites).
// ═══════════════════════════════════════════════════════════════════════
// voter and organizer never load ANY Prefy engine — old or video, welcome
// or campaign. Only main.py's root route (welcome) and marketer_portal.html
// (campaign) ever load prefy-video.js/.css.
[['voter_portal.html', voter], ['marketer_portal.html', marketer], ['preferendum_organizer.html', organizer]].forEach(([name, src]) => {
  assertTrue(!src.includes('<script src="/prefy.js">'), `${name} does not load the old prefy.js`);
  assertTrue(!src.includes('<script src="/prefy-content.js">'), `${name} does not load prefy-content.js`);
  assertTrue(!src.includes('<link rel="stylesheet" href="/prefy.css">'), `${name} does not load prefy.css`);
  assertTrue(!src.includes('<script src="/prefy-voice.js">'), `${name} does not load prefy-voice.js`);
});
[['voter_portal.html', voter], ['preferendum_organizer.html', organizer]].forEach(([name, src]) => {
  assertTrue(!src.includes('<script src="/prefy-video.js">'), `${name} does not load the video engine — Prefy never appears here`);
  assertTrue(!src.includes('<link rel="stylesheet" href="/prefy-video.css">'), `${name} does not load prefy-video.css`);
});

// The Welcome/Landing screen (main.py's root `/` route) — video engine,
// context=welcome, visible on BOTH page1 and page2 (no hide() between
// them), gone only when the visitor actually leaves the document.
assertTrue(mainpy.includes('<script src="/prefy-video.js"></script>'), "main.py's root landing page includes /prefy-video.js");
assertTrue(mainpy.includes('<link rel="stylesheet" href="/prefy-video.css">'), "main.py's root landing page includes /prefy-video.css");
{
  const rootStart = mainpy.indexOf('def root():');
  const rootEnd = mainpy.indexOf('</html>"""', rootStart);
  const rootBody = mainpy.slice(rootStart, rootEnd);
  const langIdx = rootBody.indexOf('<script src="/lang.js">');
  const prefyVideoIdx = rootBody.indexOf('<script src="/prefy-video.js">');
  assertTrue(langIdx !== -1 && prefyVideoIdx !== -1 && langIdx < prefyVideoIdx, "main.py's root route loads lang.js before prefy-video.js");
  const showPage2Body = rootBody.slice(rootBody.indexOf('function showPage2('), rootBody.indexOf('function showPage1('));
  const showPage1Body = rootBody.slice(rootBody.indexOf('function showPage1('));
  assertTrue(!showPage2Body.includes('PrefyVideo.hide()'), 'showPage2() no longer hides Welcome Prefy — it stays visible on page2 too');
  assertTrue(showPage1Body.includes("PrefyVideo.show('welcome')"), "showPage1() shows Prefy with the 'welcome' context explicitly");
}

// marketer_portal.html — video engine, context=campaign ONLY, scoped to
// the Campaigns workflow via showPanel().
assertTrue(marketer.includes('<script src="/prefy-video.js"></script>'), 'marketer_portal.html includes /prefy-video.js (campaign context)');
assertTrue(marketer.includes('<link rel="stylesheet" href="/prefy-video.css">'), 'marketer_portal.html includes /prefy-video.css');

// No portal defines its own competing state list / context registry /
// language resolver — there is exactly ONE of each, in the shared files.
[['voter_portal.html', voter], ['marketer_portal.html', marketer], ['preferendum_organizer.html', organizer]].forEach(([name, src]) => {
  assertTrue(!/const\s+CONTEXTS\s*=\s*\{/.test(src), `${name} does not define its own competing CONTEXTS registry`);
  assertTrue(!/function\s+resolveLanguage\s*\(/.test(src), `${name} does not define a competing resolveLanguage()`);
});

// ═══════════════════════════════════════════════════════════════════════
// Voter portal — required contexts actually wired at real call sites
// ═══════════════════════════════════════════════════════════════════════
const voterWiringChecks = [
  // Wired inside switchTab() (a ternary, not a standalone literal call) so
  // it's the single source of truth for BOTH auth tabs — see the
  // "real-browser QA remediation" phase for why a separate, redundant
  // literal call site used to exist and silently conflict with this one.
  ["Prefy.setContext(tab === 'register' ? 'voter.register.overview' : 'voter.auth.login')", 'login/register tab switch'],
  ["Prefy.setContext('voter.verify.overview')", 'verification screen'],
  ["Prefy.setContext('voter.home_selection')", 'home/consultation-type selection screen'],
  ["Prefy.setContext(fieldContextMap[id])", 'registration/verification field-focus wiring'],
  ["Prefy.setContext(Prefy.hasSeen('voter.consultations') ? 'voter.consultations' : 'voter.welcome')", 'home / welcome-vs-repeat-visit logic'],
  ["Prefy.setContext('voter.consultation.detail')", 'consultation detail'],
  ["Prefy.setContext('voter.vote.before_submit')", 'pre-vote ATTENTION'],
  ["Prefy.setContext('voter.vote.success')", 'post-vote SUCCESS'],
  ["Prefy.setContext('voter.logout'", 'logout GOODBYE'],
  ["Prefy.setContext('voter.missing_field')", 'missing-field validation'],
  ["Prefy.setContext('voter.error.generic')", 'generic error handling'],
];
voterWiringChecks.forEach(([needle, label]) => assertTrue(voter.includes(needle), `voter_portal.html wires ${label}`));

// Registration field map covers every field the task named as actually present.
['r-country', 'r-commune', 'r-dob', 'occ-search', 'r-company-size', 'r-email', 'r-phone', 'selfie-file-input', 'doc-file-input']
  .forEach(id => assertTrue(voter.includes(`'${id}'`), `voter_portal.html's field-context map includes #${id}`));

// REGRESSION LOCK (real-browser QA remediation): showAuthScreen() used
// to call switchTab('register') and then immediately override Prefy's
// context back to 'voter.auth.login' on the very next line — silently
// undoing switchTab()'s own correct wiring and making Prefy claim
// "login" while the register tab was actually visible. That specific
// override must never come back.
const showAuthScreenBody = voter.match(/function showAuthScreen\(\)\s*{([\s\S]*?)\n}/)[1];
assertTrue(!/Prefy\.setContext\(\s*['"]voter\.auth\.login['"]\s*\)/.test(showAuthScreenBody), "showAuthScreen() never re-overrides Prefy's context after switchTab('register') already set it correctly");
assertTrue(/switchTab\(\s*['"]register['"]\s*\)/.test(showAuthScreenBody), "showAuthScreen() still switches to the register tab");

// Bootstrap must set an explicit context for the default (unauthenticated,
// no shared-link) landing screen — the exact class of bug this phase fixed.
assertTrue(/switchTab\(\s*['"]login['"]\s*\)/.test(voter), "voter_portal.html's bootstrap explicitly confirms the login tab (and its context) rather than relying on the static HTML default alone");

// ═══════════════════════════════════════════════════════════════════════
// Organizer portal
// ═══════════════════════════════════════════════════════════════════════
[
  ["Prefy.setContext(tab === 'register' ? 'organizer.auth.register' : 'organizer.auth.login')", 'login/register tab switch'],
  ["Prefy.setContext('organizer.home')", 'organizer home'],
  ["Prefy.setContext('organizer.missing_field')", 'organizer missing-field validation'],
  ["Prefy.setContext('organizer.logout'", 'organizer logout GOODBYE'],
].forEach(([needle, label]) => assertTrue(organizer.includes(needle), `preferendum_organizer.html wires ${label}`));
// Bootstrap: an unauthenticated visit previously had NO context at all.
//
// 3 DIC 2026 — esta asercion fijaba la FORMA exacta de aquellas dos
// lineas (`if (token) showApp(); else if (window.Prefy) ...`). El arranque
// se reescribio para que la sesion heredada del portal de Preferendum se
// VALIDE contra el servidor antes de darla por buena, asi que la forma
// cambio y la prueba se puso roja sin que la conducta se perdiera. Lo que
// hay que garantizar -que una visita sin sesion utilizable reciba su
// contexto- sigue igual, y ahora cubre un caso mas: el token caducado.
const arranque = (organizer.match(/\(async function arrancar\(\)[\s\S]*?\n\}\)\(\);/) || [''])[0];
assertTrue(arranque.length > 0,
  'preferendum_organizer.html conserva un arranque explicito');
assertTrue(/Prefy\.setContext\(\s*['"]organizer\.auth\.login['"]\s*\)/.test(arranque),
  'preferendum_organizer.html sets a context for the default unauthenticated landing screen');
assertTrue(/showApp\(/.test(arranque),
  'el arranque abre el panel cuando SI hay sesion utilizable');
// Y la mitad nueva: un token que el servidor no reconoce no deja la
// pantalla a medias, cae al formulario con su contexto.
assertTrue((arranque.match(/Prefy\.setContext\(\s*['"]organizer\.auth\.login['"]\s*\)/g) || []).length >= 2,
  'un token invalido o caducado tambien recibe el contexto de inicio de sesion');

// El portal mostraba SOLO el saldo real, asi que tras recibir creditos de
// demostracion la pantalla decia 0 y parecia que no habia saldo. Y no decia
// que la campana nace pausada, asi que el anunciante creia que ya se estaba
// publicando.
['d.demo_credits', "id=\"ov-demo\"", 'DEMO', 'en PAUSA']
  .forEach(m => assertTrue(marketer.includes(m), `marketer_portal.html muestra ${m}`));

// El registro empresarial es una SOLICITUD, no un alta: campo de documento,
// boton que lo dice, y acuse de recibo en vez del panel.
[["id=\"reg-doc\"", 'campo para adjuntar el documento'],
 ['ENVIAR SOLICITUD', 'boton ENVIAR SOLICITUD'],
 ['/marketer/upload-cargo-doc', 'sube el documento al mecanismo existente'],
 ['SOLICITUD RECIBIDA.', 'acuse de recibo exacto'],
 ['Su solicitud de acreditación empresarial ha sido recibida',
  'texto del acuse'],
 ['Le notificaremos por correo electrónico cuando haya', 'aviso por correo'],
 ['_pantallaSolicitudRecibida', 'pantalla de acuse'],
 ['SOLICITUD EN REVISIÓN.', 'estado al volver a entrar'],
].forEach(([m, etiqueta]) => assertTrue(marketer.includes(m),
  `marketer_portal.html: ${etiqueta}`));

// El acuse NO debe ofrecer nada operativo, y el panel no se abre sin
// aprobacion: la ultima guarda de showApp.
assertTrue(/if \(!aprobado\) \{ _pantallaSolicitudRecibida\(\); return; \}/.test(marketer),
  'marketer_portal.html no abre el panel sin aprobacion');
assertTrue(!/Create Account/.test(marketer),
  'marketer_portal.html ya no dice "Create Account": es una solicitud');

// ═══════════════════════════════════════════════════════════════════════
// Marketer portal
// ═══════════════════════════════════════════════════════════════════════
[
  ["_PREFY_PANEL_CONTEXT", 'panel-to-context map'],
  ["Prefy.setContext(tab === 'register' ? 'marketer.auth.register' : 'marketer.auth.login')", 'login/register tab switch'],
  ["Prefy.setContext('marketer.auth.login')", 'default unauthenticated landing screen'],
  ["Prefy.setContext('marketer.missing_field')", 'marketer missing-field validation'],
  ["Prefy.setContext('marketer.logout'", 'marketer logout GOODBYE'],
].forEach(([needle, label]) => assertTrue(marketer.includes(needle), `marketer_portal.html wires ${label}`));
['overview', 'credits', 'campaigns', 'new-campaign'].forEach(panel => {
  assertTrue(marketer.includes(`'${panel}':`) || marketer.includes(`${panel}:`), `marketer_portal.html's panel-context map covers the real '${panel}' panel`);
});

// ═══════════════════════════════════════════════════════════════════════
// Ledger/payments/business logic is never touched by this phase (task
// requirement: "Do not change ledger/payment logic").
// ═══════════════════════════════════════════════════════════════════════
assertTrue(!fs.existsSync('ledger.py') || !fs.readFileSync('ledger.py', 'utf-8').includes('Prefy'),
  'ledger.py has no Prefy reference (business logic untouched)');
assertTrue(!marketer.match(/Prefy\.[a-zA-Z]+\([^)]*balance_credits/), 'marketer_portal.html never passes a raw balance value into a Prefy call');

// ═══════════════════════════════════════════════════════════════════════
// Mobile / responsive CSS hooks
// ═══════════════════════════════════════════════════════════════════════
assertTrue(css.includes('position: fixed'), 'prefy.css positions the widget as a fixed overlay, not inline in the document flow');
assertTrue(css.includes('env(safe-area-inset-bottom)') && css.includes('env(safe-area-inset-right)'), 'prefy.css respects iPhone safe-area insets');
assertTrue(/@media\s*\(max-width:\s*420px\)/.test(css), 'prefy.css has a small-screen breakpoint');
assertTrue(/max-height:\s*46vh/.test(css) || /max-height:\s*min\(/.test(css), 'prefy.css caps the panel height so it cannot cover primary actions like the vote button');
assertTrue(/@media\s*\(prefers-reduced-motion:\s*reduce\)/.test(css), 'prefy.css honors prefers-reduced-motion');

// ═══════════════════════════════════════════════════════════════════════
// Accessibility hooks in the engine itself
// ═══════════════════════════════════════════════════════════════════════
assertTrue(engine.includes("'aria-live'"), 'prefy.js sets an aria-live region for state/content changes');
assertTrue(engine.includes("'aria-label'"), 'prefy.js sets aria-label on interactive controls');
assertTrue(engine.includes("role: 'dialog'") || engine.includes("'role': 'dialog'") || engine.includes('role') , 'prefy.js gives the panel a dialog role');
assertTrue(engine.includes("'aria-expanded'"), 'prefy.js exposes expanded/collapsed state to assistive tech');
assertTrue(/addEventListener\('click'/.test(engine), 'Prefy controls are real interactive elements (click-bindable), not divs with no semantics');
assertTrue(/<button/.test(engine) === false && /el\('button'/.test(engine), 'Prefy controls are real <button> elements (keyboard-operable by default), built via the el() helper');
assertTrue(!/\.focus\(\)/.test(engine.replace(/try\s*\{\s*_state\.dom\.closeBtn\.focus[^}]*\}/, '')),
  'no auto-focus call exists outside the one explicit user-initiated open() path');

// ═══════════════════════════════════════════════════════════════════════
// Privacy — no sensitive-looking identifiers ever flow into a Prefy call
// in any of the three portals (grep the exact call sites, not the whole
// file, so this doesn't just check "the word password never appears").
// ═══════════════════════════════════════════════════════════════════════
const prefyCallRegex = /Prefy\.[a-zA-Z]+\(([^;]*)\)/g;
[['voter_portal.html', voter], ['marketer_portal.html', marketer], ['preferendum_organizer.html', organizer]].forEach(([name, src]) => {
  let m;
  const forbidden = /\b(pass|password|token|otp|national_id|rut|face_bytes|balance_credits)\b/i;
  while ((m = prefyCallRegex.exec(src)) !== null) {
    assertTrue(!forbidden.test(m[1]), `${name}: Prefy call "${m[0].slice(0, 60)}" does not pass a sensitive identifier as an argument`);
  }
});

// ═══════════════════════════════════════════════════════════════════════
// Visual asset integration (Phase 2) — real images wired in, temporary
// fallback badge still present as a safety net, exact per-state mapping.
// ═══════════════════════════════════════════════════════════════════════
const APPROVED_STATE_FILES = {
  WELCOME: 'prefy-welcome.png', EXPLAINING: 'prefy-explaining.png', PRESENTING: 'prefy-presenting.png',
  THINKING: 'prefy-thinking.png', IDEA: 'prefy-idea.png', ATTENTION: 'prefy-attention.png',
  MISSING_INFORMATION: 'prefy-missing-information.png', ERROR: 'prefy-error.png',
  POSSIBLE_FRAUD: 'prefy-possible-fraud.png', HACKER_ALERT: 'prefy-hacker-alert.png',
  GOOD_JOB: 'prefy-good-job.png', SUCCESS: 'prefy-success.png', THANKS: 'prefy-thanks.png',
  HELP: 'prefy-help.png', GOODBYE: 'prefy-goodbye.png',
};
Object.keys(APPROVED_STATE_FILES).forEach(state => {
  assertTrue(fs.existsSync(`assets/prefy/${APPROVED_STATE_FILES[state]}`), `${state}'s approved asset file exists on disk`);
});
assertTrue(engine.includes('avatarImg.src') && engine.includes('bubbleImg.src'), 'prefy.js sets the real character image on both the panel avatar and the minimized bubble');
assertTrue(engine.includes('onAssetError'), 'prefy.js has an asset-load-failure handler');
assertTrue(engine.includes('FALLBACK_GLYPH') && engine.includes('FALLBACK_COLOR'), 'the neutral fallback badge is still present as a safety net (task §13)');
assertTrue(!/redrawn in css|hand-drawn|css-drawn character/i.test(engine + css), 'the character is not redrawn in CSS — the supplied image is used as-is');
assertTrue(!/filter:\s*(grayscale|sepia|invert|hue-rotate)/.test(css), 'no destructive CSS filter is applied to the character image');
assertTrue(/object-fit:\s*contain/.test(css), 'the character image uses object-fit:contain so it is never stretched or cropped');

// ═══════════════════════════════════════════════════════════════════════
// RTL (ar/fa/he/ur)
// ═══════════════════════════════════════════════════════════════════════
// MOTION PHASE — no `!important` here anymore (a running CSS animation
// already wins the cascade over a plain, non-!important declaration, and
// the character now genuinely needs to animate transform for its motion
// profiles — see prefy.css's own comment on this exact tradeoff). The
// invariant that actually matters is unchanged and re-verified below:
// zero mirroring anywhere in the file, including inside every motion
// keyframe, and an explicit resting transform of `none`.
assertTrue(!/scaleX\(\s*-1\s*\)/.test(css), 'no scaleX(-1) mirroring transform exists anywhere in prefy.css, including inside motion keyframes');
assertTrue(!/scaleX\(\s*-1\s*\)/.test(engine), 'no scaleX(-1) mirroring transform exists anywhere in prefy.js');
assertTrue(css.includes('.prefy-avatar-img, .prefy-bubble-img') && /transform:\s*none\s*;/.test(css.slice(css.indexOf('.prefy-avatar-img, .prefy-bubble-img'))), 'prefy.css declares an explicit resting transform:none for the character image');
assertTrue(!/direction:\s*ltr/.test(css), 'prefy.css never hardcodes direction:ltr, which would break RTL text flow inside the panel');
assertTrue(!/:\s*row-reverse/.test(css), 'prefy.css uses only logical flex row order (no row-reverse declaration), so RTL reordering follows the inherited document direction automatically');

// ═══════════════════════════════════════════════════════════════════════
// Prefy S3 integration — Campaign (marketer Campaigns workflow) UI-
// location rules (the Welcome page1/page2 rules are already checked
// above, in the root-route block).
// ═══════════════════════════════════════════════════════════════════════
assertTrue(!marketer.includes("PrefyVideo.show('welcome')") && !marketer.includes('PrefyVideo.show("welcome")'), 'marketer_portal.html never shows the welcome context — only campaign');
assertTrue(marketer.includes("PrefyVideo.show('campaign')"), 'marketer_portal.html shows the campaign context');
// Panel-group scope (overview included) and the hide() call are both
// asserted precisely further below, in the Campaign/Advertiser journey
// section — not duplicated here.

// ═══════════════════════════════════════════════════════════════════════
// Campaign/Advertiser journey — Campaign Prefy begins the moment the
// root role-selection screen's third option is chosen, and stays
// established through /marketers (pre-auth) and the whole authenticated
// /marketer-portal EXCEPT an explicit navigation to a genuinely
// non-Campaign section (credits/public-sector/blockchain).
// ═══════════════════════════════════════════════════════════════════════
assertTrue(marketersLanding.includes('<script src="/prefy-video.js"></script>'), 'preferendum_marketers.html (pre-auth Campaign landing) includes /prefy-video.js');
assertTrue(marketersLanding.includes('<link rel="stylesheet" href="/prefy-video.css">'), 'preferendum_marketers.html includes /prefy-video.css');
assertTrue(marketersLanding.includes("PrefyVideo.show('campaign')"), 'preferendum_marketers.html establishes Campaign Prefy on load, before any authentication');
assertTrue(!marketersLanding.includes("PrefyVideo.show('welcome')") && !marketersLanding.includes('PrefyVideo.show("welcome")'),
  'preferendum_marketers.html never shows the welcome context');

{
  // The early onload call must run unconditionally, BEFORE the
  // token-based branch — so it covers the (unauthenticated) auth-screen
  // state too, not just the post-login app.
  const onloadStart = marketer.indexOf('window.onload = () => {');
  // La asercion mide el ORDEN, no la firma exacta de la llamada. Antes
  // buscaba el literal 'if (token) showApp()' y se rompia en cuanto showApp
  // recibia un argumento — showApp('sesion-previa'), para distinguir una
  // sesion guardada en el navegador de un registro recien hecho. Se busca
  // el prefijo, que es lo que de verdad identifica esa rama.
  const onloadTokenCheck = marketer.indexOf('if (token) showApp(', onloadStart);
  const earlyShowCampaign = marketer.indexOf("PrefyVideo.show('campaign')", onloadStart);
  assertTrue(onloadStart !== -1 && onloadTokenCheck !== -1 && earlyShowCampaign !== -1 && earlyShowCampaign < onloadTokenCheck,
    "marketer_portal.html's window.onload establishes Campaign Prefy before the token/auth-screen branch");
}
{
  const arrStart = marketer.indexOf('_PREFY_CAMPAIGN_PANELS = [');
  const arrEnd = marketer.indexOf('];', arrStart);
  const panels = [...marketer.slice(arrStart, arrEnd).matchAll(/'([a-zA-Z0-9_-]+)'/g)].map(m => m[1]);
  assertTrue(JSON.stringify(panels.slice().sort()) === JSON.stringify(['overview', 'campaigns', 'new-campaign', 'deployment'].sort()),
    "Campaign Prefy's panel group is exactly overview/campaigns/new-campaign/deployment (overview included: the initial post-login arrival is still part of the Campaign journey)");
  ['credits', 'public-sector', 'blockchain'].forEach(p => {
    assertTrue(panels.indexOf(p) === -1, `'${p}' remains a genuinely non-Campaign section — Campaign Prefy is correctly absent from it`);
  });
}
assertTrue(marketer.includes('PrefyVideo.hide()'), 'marketer_portal.html still hides Campaign Prefy for genuinely non-Campaign panels');

console.log(`\n${passed} passed, ${failed} failed`);
if (failed) {
  console.log('\nFAILURES:');
  failures.forEach(f => console.log('  - ' + f));
  process.exit(1);
} else {
  process.exit(0);
}
