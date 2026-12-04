// Opt-in Google Analytics 4 for the public GitHub Pages copy only. scripts/deploy-page.sh adds it;
// the local console never loads it. Nothing is requested from Google until the visitor allows it.
(() => {
  const id = 'G-F7CFZGY87C';
  const origin = 'https://keyvanarasteh.github.io';
  const key = 'oslab-analytics:v1';
  const prefix = 'oslab';
  if (location.origin !== origin || !document.currentScript) return;
  const base = new URL('./', document.currentScript.src).pathname;

  const denied = { analytics_storage: 'denied', ad_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied' };
  // [title, question, allow, decline, settings, privacy, choice could not be saved]
  const copy = {
    en: ['Optional analytics', 'Allow Google Analytics to count visits to this public site? It stays off unless you allow it.', 'Allow analytics', 'Decline', 'Analytics', 'Privacy', 'This browser could not save your choice, so analytics stays off.'],
    tr: ['İsteğe bağlı analitik', 'Google Analytics bu herkese açık siteye yapılan ziyaretleri saysın mı? İzin vermedikçe kapalıdır.', 'Analitiğe izin ver', 'Reddet', 'Analitik', 'Gizlilik', 'Tarayıcı seçiminizi kaydedemedi; analitik kapalı kalıyor.'],
    de: ['Optionale Analyse', 'Darf Google Analytics Besuche dieser öffentlichen Website zählen? Ohne deine Erlaubnis bleibt es aus.', 'Analyse erlauben', 'Ablehnen', 'Analyse', 'Datenschutz', 'Der Browser konnte deine Auswahl nicht speichern. Die Analyse bleibt aus.'],
    fr: ['Mesure d’audience facultative', 'Autoriser Google Analytics à compter les visites de ce site public ? Elle reste désactivée sans votre accord.', 'Autoriser', 'Refuser', 'Audience', 'Confidentialité', 'Le navigateur n’a pas pu enregistrer votre choix. La mesure reste désactivée.'],
    es: ['Analítica opcional', '¿Permitir que Google Analytics cuente las visitas a este sitio público? Está desactivada si no la permites.', 'Permitir analítica', 'Rechazar', 'Analítica', 'Privacidad', 'El navegador no pudo guardar tu elección. La analítica sigue desactivada.'],
    it: ['Statistiche facoltative', 'Consentire a Google Analytics di contare le visite a questo sito pubblico? Resta disattivato senza il tuo consenso.', 'Consenti', 'Rifiuta', 'Statistiche', 'Privacy', 'Il browser non ha potuto salvare la scelta. Le statistiche restano disattivate.'],
    fa: ['آمار بازدید اختیاری', 'گوگل آنالیتیکس بازدیدهای این سایت عمومی را بشمارد؟ تا اجازه ندهی خاموش است.', 'اجازه می‌دهم', 'رد می‌کنم', 'آمار بازدید', 'حریم خصوصی', 'مرورگر نتوانست انتخاب شما را ذخیره کند؛ آمار خاموش می‌ماند.'],
    ar: ['تحليلات اختيارية', 'هل تسمح لـ Google Analytics بإحصاء زيارات هذا الموقع العام؟ يظل متوقفاً ما لم تسمح.', 'السماح', 'رفض', 'التحليلات', 'الخصوصية', 'تعذّر على المتصفح حفظ اختيارك، لذا تبقى التحليلات متوقفة.']
  };

  let script;
  let sent = false;
  let loadFailed = false;
  let unsaved = false;
  let sync = () => {};
  // Fallback for a decline that storage rejects: a session cookie that outranks the stored choice.
  const declined = `${prefix}_declined`;
  const saved = () => {
    if (document.cookie.split(';').some((cookie) => cookie.trim() === `${declined}=1`)) return 'denied';
    try { return localStorage.getItem(key); } catch { return 'unavailable'; }
  };

  function clearCookies() {
    for (const cookie of document.cookie.split(';')) {
      const name = cookie.trim().split('=', 1)[0];
      if (name !== `${prefix}_ga` && !name.startsWith(`${prefix}_ga_`)) continue;
      document.cookie = `${name}=; Max-Age=0; Path=${base}; SameSite=Lax`;
      document.cookie = `${name}=; Max-Age=0; Path=${base}; SameSite=Lax; Domain=${location.hostname}`;
    }
  }

  function stop() {
    window[`ga-disable-${id}`] = true;
    script?.remove();
    script = undefined;
    clearCookies();
  }

  // Campaign data can be read from the document URL, so query and fragment visits are skipped.
  const eligible = () => !location.search && !location.hash && navigator.onLine;
  const allowed = () => !unsaved && saved() === 'granted';

  // Commands go to the queue the Google tag reads. It expects `arguments` objects.
  function gtag() { (window.dataLayer ??= []).push(arguments); }
  const fields = () => ({ page_location: origin + location.pathname, page_referrer: 'about:blank', page_title: document.title, ignore_referrer: true });

  function view() {
    window[`ga-disable-${id}`] = false;
    gtag('event', 'page_view', { ...fields(), send_to: id });
  }

  // The tag runs once per document, so a repeated call never counts a visit twice.
  function load() {
    if (!allowed() || !eligible()) return;
    if (sent) {
      window[`ga-disable-${id}`] = false;
      return;
    }
    if (script) return;
    loadFailed = false;
    window[`ga-disable-${id}`] = false;
    gtag('consent', 'default', denied);
    const pending = (script = document.createElement('script'));
    pending.async = true;
    pending.referrerPolicy = 'no-referrer';
    pending.src = `https://www.googletagmanager.com/gtag/js?id=${id}`;
    pending.onload = () => {
      if (pending !== script) return;
      if (!allowed() || !eligible()) return stop();
      sent = true;
      const settings = { ...fields(), send_page_view: false, allow_google_signals: false, allow_ad_personalization_signals: false, cookie_prefix: prefix, cookie_path: base, cookie_domain: location.hostname };
      gtag('consent', 'update', { ...denied, analytics_storage: 'granted' });
      // The tag configures itself on `js`, so global settings must come first.
      gtag('set', settings);
      gtag('js', new Date());
      gtag('config', id, settings);
      view();
    };
    // A failed request must not block a later attempt.
    pending.onerror = () => {
      pending.remove();
      if (pending !== script) return;
      script = undefined;
      loadFailed = true;
    };
    document.head.append(pending);
  }

  function start() {
    const [title, question, allow, decline, settings, privacy, unsavedText] = copy[document.documentElement.lang] ?? copy.en;
    const style = document.createElement('style');
    style.textContent = '.pa-box,.pa-open{position:fixed;z-index:2147483000;inset-inline-end:12px;bottom:12px;background:#111827;color:#f9fafb;border:1px solid #4b5563;border-radius:8px;font:14px/1.5 system-ui,sans-serif}.pa-box{width:min(400px,calc(100% - 24px));padding:16px}.pa-box[hidden],.pa-open[hidden],.pa-box [role=status]:empty{display:none}.pa-box p{margin:6px 0 12px}.pa-box button{margin-inline-end:8px;padding:6px 12px;border:1px solid #6b7280;border-radius:6px;background:transparent;color:inherit;cursor:pointer}.pa-box a{color:inherit;text-decoration:underline}.pa-open{padding:4px 10px;font-size:12px;cursor:pointer;opacity:.8}';
    const box = document.createElement('section');
    box.className = 'pa-box';
    box.setAttribute('aria-label', title);
    const heading = document.createElement('strong');
    heading.textContent = title;
    const text = document.createElement('p');
    text.textContent = question;
    const open = document.createElement('button');
    open.type = 'button';
    open.className = 'pa-open';
    open.textContent = settings;
    const show = (visible) => { box.hidden = !visible; open.hidden = visible; };
    const status = document.createElement('p');
    status.setAttribute('role', 'status');
    const choose = (value) => {
      let failed = false;
      try {
        localStorage.setItem(key, value);
      } catch {
        failed = true;
        // A rejected write must not leave an earlier grant for the next page.
        try { localStorage.removeItem(key); } catch { /* Storage is blocked. */ }
      }
      if (!failed) document.cookie = `${declined}=; Max-Age=0; Path=${base}; SameSite=Lax`;
      else if (value === 'denied') document.cookie = `${declined}=1; Path=${base}; SameSite=Lax`;
      // Any failed write overrides what is still stored, so an old grant cannot return.
      unsaved = failed;
      // Declining needs nothing saved to be honoured, so only a failed grant is explained.
      status.textContent = failed && value === 'granted' ? unsavedText : '';
      show(status.textContent !== '');
      if (value === 'granted' && !failed) load();
      else stop();
    };
    const button = (label, value) => {
      const element = document.createElement('button');
      element.type = 'button';
      element.textContent = label;
      element.addEventListener('click', () => choose(value));
      return element;
    };
    const link = document.createElement('a');
    link.href = `${base}legal/privacy/`;
    link.textContent = privacy;
    box.append(heading, text, button(allow, 'granted'), button(decline, 'denied'), link, status);
    open.addEventListener('click', () => { show(true); box.querySelector('button').focus(); });
    document.head.append(style);
    document.body.append(box, open);
    sync = () => {
      const choice = saved();
      // An unreadable choice still shows the prompt, which then explains why.
      if (choice === 'unavailable') status.textContent = unsavedText;
      // After a failed write, only an unexplained grant keeps the prompt open on this page.
      show(unsaved ? status.textContent !== '' : choice !== 'granted' && choice !== 'denied');
      if (allowed()) load();
      else stop();
    };
    sync();
    addEventListener('storage', (event) => {
      if (event.key !== key && event.key !== null) return;
      // A choice another tab could save replaces this tab's failed write.
      unsaved = false;
      status.textContent = '';
      sync();
    });
    addEventListener('pageshow', (event) => {
      if (!event.persisted) return;
      const counted = sent;
      sync();
      // Returning with Back or Forward is a new visit.
      if (counted && allowed() && eligible()) view();
    });
    addEventListener('offline', () => { window[`ga-disable-${id}`] = true; });
    // Resume a loaded tag or retry a failed one. Pages opened offline are not replayed.
    addEventListener('online', () => { if (sent || loadFailed) load(); });
  }

  if (document.readyState === 'complete') start();
  else addEventListener('load', start, { once: true });
})();
