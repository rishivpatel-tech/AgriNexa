/**
 * AgriNexa automatic client-side translation engine.
 *
 * Text is translated with Google's public client endpoint. Successful phrase
 * translations are cached per language in localStorage, so repeat renders and
 * later page visits can be translated synchronously without another request.
 */
(function () {
    'use strict';

    if ((window.AgriNexaI18n || window.TelhanI18n)?.automatic) return;

    const STORAGE_KEY = 'AgriNexa_lang';
    const LEGACY_STORAGE_KEY = 'selected_lang';
    const CACHE_PREFIX = 'AgriNexa_trans_cache_v3_';
    const DEFAULT_LANG = 'en';
    const TRANSLATE_ENDPOINT = 'https://translate.googleapis.com/translate_a/single';
    const MAX_REQUEST_TEXT_LENGTH = 1200;
    const MAX_CONCURRENT_REQUESTS = 5;

    const SUPPORTED_LANGUAGES = {
        en: { name: 'English', english: 'English' }
    };

    const LANGUAGE_SCRIPT_PATTERNS = {};
    const INDIAN_SCRIPT_PATTERN = /[\u0900-\u0D7F]/;

    // Source strings for UI nodes that JavaScript intentionally renders empty.
    // Their translations still go through the automatic translation/cache path.
    const SOURCE_FALLBACKS = {
        ai_welcome: 'Hello! How can I help with your farming today?',
        help_title: 'Help & Support',
        help_intro: 'Find answers to common questions or contact our support team.',
        common_questions: 'Common Questions',
        contact_support: 'Contact Support'
    };

    // Stable login translations prevent mixed-language content when the
    // public translation endpoint is slow or rate limited.
    const LOCAL_UI_TRANSLATIONS = {
        national_oilseed_mission: {
            en: 'National Oilseed Mission'
        },
        platform_description: {
            en: "India's digital agriculture and auction platform connecting farmers directly with buyers."
},
        transparent_bidding: {
            en: 'Transparent Live Bidding'
        },
        transparent_bidding_desc: {
            en: 'Get the best price directly from verified buyers.'
},
        accurate_weather_advice: {
            en: 'Accurate Weather Advice'
        },
        accurate_weather_advice_desc: {
            en: 'Real-time rainfall, temperature, and crop protection guidance.'
},
        government_schemes_subsidies: {
            en: 'Government Schemes and Subsidies'
        },
        government_schemes_subsidies_desc: {
            en: 'Check eligibility and apply for available schemes.'
},
        ministry_footer: {
            en: 'AgriNexa. Ministry of Agriculture and Farmers Welfare.'
},
        mobile_helper: {
            en: 'Enter a 10-digit Indian mobile number'
        },
        other_users: {
            en: 'Other users?'
        },
        buyer_portal: {
            en: 'Buyer Portal'
        },
        admin_portal: {
            en: 'Admin Portal'
        }
    };

    // A few proper names need an intentional localized form rather than
    // relying on machine translation (for example, government scheme titles).
    const TRANSLATION_OVERRIDES = {
        'AgriNexa': {
            en: 'AgriNexa'
        },
        'AI Assistant': {
            en: 'AI Assistant'
        }
    };

    const SKIP_SELECTOR = [
        'script',
        'style',
        'noscript',
        'template',
        'svg',
        'canvas',
        'code',
        'pre',
        'iframe',
        '[translate="no"]',
        '[data-i18n-ignore]',
        '[data-i18n-resolved="true"]',
        '.notranslate',
        '.agri-lang-menu',
        '.agri-lang-item',
        '[data-language-label]',
        '#topbar-user-name',
        '#farmer-name-greeting'
    ].join(',');

    const TRANSLATABLE_ATTRIBUTES = ['placeholder', 'title', 'aria-label', 'alt'];
    const OBSERVED_ATTRIBUTES = [
        'class', 'style', 'hidden', 'open', 'placeholder', 'title',
        'aria-label', 'alt', 'value', 'data-i18n', 'data-i18n-attr'
    ];

    const phraseCaches = new Map();
    const dirtyCaches = new Set();
    const pendingTranslations = new Map();
    const failedTranslations = new Map();
    const requestQueue = [];
    const originalTextNodes = new WeakMap();
    const appliedTextNodes = new WeakMap();
    const originalAttributes = new WeakMap();
    const appliedAttributes = new WeakMap();
    const queuedRoots = new Set();
    const textNodeRetryCounts = new WeakMap();
    const attributeRetryCounts = new WeakMap();

    let activeRequests = 0;
    let activeLanguage = readStoredLanguage();
    let languageVersion = 0;
    let observer = null;
    let mutationTimer = null;
    let cacheWriteTimer = null;

    function isSupportedLanguage(lang) {
        return Boolean(lang && SUPPORTED_LANGUAGES[String(lang).toLowerCase()]);
    }

    function readStoredLanguage() {
        const serverLanguage = String(window.AgriNexa_SERVER_LANG || '').toLowerCase();
        if (isSupportedLanguage(serverLanguage)) return serverLanguage;

        try {
            const stored = localStorage.getItem(STORAGE_KEY);
            if (isSupportedLanguage(stored)) return stored.toLowerCase();

            // Keep compatibility with older pages while migrating to one key.
            const legacy = localStorage.getItem(LEGACY_STORAGE_KEY) || localStorage.getItem('app_language');
            if (isSupportedLanguage(legacy)) {
                localStorage.setItem(STORAGE_KEY, legacy.toLowerCase());
                localStorage.removeItem('app_language');
                return legacy.toLowerCase();
            }
        } catch (error) {
            // Storage can be disabled in privacy modes; translation still works.
        }

        const documentLang = (document.documentElement.lang || '').toLowerCase().split('-')[0];
        return isSupportedLanguage(documentLang) ? documentLang : DEFAULT_LANG;
    }

    function saveLanguage(lang) {
        try {
            localStorage.setItem(STORAGE_KEY, lang);
            localStorage.setItem(LEGACY_STORAGE_KEY, lang);
        } catch (error) {
            console.warn('[i18n] Unable to persist the selected language.', error);
        }
    }

    function googleCookieDomainSuffix() {
        const hostname = window.location.hostname;
        return hostname && hostname.includes('.') && !/^\d+(?:\.\d+){3}$/.test(hostname)
            ? `; domain=${hostname}`
            : '';
    }

    function clearGoogleTranslateCookie() {
        const expired = 'Thu, 01 Jan 1970 00:00:00 GMT';
        document.cookie = `googtrans=; expires=${expired}; path=/; SameSite=Lax`;
        const domain = googleCookieDomainSuffix();
        if (domain) document.cookie = `googtrans=; expires=${expired}; path=/${domain}; SameSite=Lax`;
    }

    function setGoogleTranslateCookie(lang) {
        clearGoogleTranslateCookie();
        const sourceLanguage = 'en';
        const value = `/${sourceLanguage}/${lang}`;
        document.cookie = `googtrans=${value}; path=/; SameSite=Lax`;
        const domain = googleCookieDomainSuffix();
        if (domain) document.cookie = `googtrans=${value}; path=/${domain}; SameSite=Lax`;
    }

    function installGoogleTranslateFallback() {
        if (!document.getElementById('AgriNexa-google-translate-css')) {
            const style = document.createElement('style');
            style.id = 'AgriNexa-google-translate-css';
            style.textContent = [
                '.goog-te-banner-frame,.goog-te-balloon-frame,.VIpgJd-ZVi9od-ORHb-OEVmcd,#goog-gt-tt{display:none!important}',
                'body{top:0!important}',
                '.goog-tooltip,.goog-tooltip:hover{display:none!important}',
                '.goog-text-highlight{background:transparent!important;border:0!important;box-shadow:none!important}',
                '#google_translate_element{display:none!important}'
            ].join('');
            document.head.appendChild(style);
        }

        if (!document.getElementById('google_translate_element')) {
            const host = document.createElement('div');
            host.id = 'google_translate_element';
            host.setAttribute('aria-hidden', 'true');
            document.body.appendChild(host);
        }

        if (typeof window.googleTranslateElementInit !== 'function') {
            window.googleTranslateElementInit = function () {
                if (!window.google?.translate?.TranslateElement) return;
                new window.google.translate.TranslateElement({
                    pageLanguage: 'en',
                    includedLanguages: Object.keys(SUPPORTED_LANGUAGES).join(','),
                    autoDisplay: false
                }, 'google_translate_element');
            };
        }

        if (window.google?.translate?.TranslateElement) {
            window.googleTranslateElementInit();
            return;
        }

        if (!document.querySelector('script[src*="translate.google.com/translate_a/element.js"]')) {
            const script = document.createElement('script');
            script.src = 'https://translate.google.com/translate_a/element.js?cb=googleTranslateElementInit';
            script.async = true;
            script.referrerPolicy = 'strict-origin-when-cross-origin';
            document.head.appendChild(script);
        }
    }

    async function syncServerLanguage(lang) {
        try {
            await fetch(`/set_language/${encodeURIComponent(lang)}`, {
                method: 'POST',
                credentials: 'same-origin',
                headers: {
                    'Accept': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest'
                }
            });
        } catch (error) {
            console.warn('[i18n] Server language sync will retry on navigation.', error);
        }
    }

    async function loadServerTranslations(lang) {
        try {
            const response = await fetch(`/api/translations/${encodeURIComponent(lang)}`, {
                method: 'GET',
                credentials: 'same-origin',
                headers: { 'Accept': 'application/json' }
            });
            if (!response.ok) return;
            const translations = await response.json();
            if (lang !== activeLanguage || !translations || typeof translations !== 'object') return;
            window.TRANSLATIONS = translations;
            applyServerKeyTranslations();
            protectAlreadyLocalizedText(lang);
            const version = ++languageVersion;
            if (document.body) scan(document.body, lang, version);
        } catch (error) {
            console.warn('[i18n] Local translation catalog unavailable.', error);
        }
    }

    function cacheFor(lang) {
        if (phraseCaches.has(lang)) return phraseCaches.get(lang);

        let cache = Object.create(null);
        try {
            const stored = JSON.parse(localStorage.getItem(`${CACHE_PREFIX}${lang}`) || '{}');
            if (stored && typeof stored === 'object' && !Array.isArray(stored)) {
                cache = Object.assign(Object.create(null), stored);
            }
        } catch (error) {
            console.warn(`[i18n] Ignoring an invalid ${CACHE_PREFIX}${lang} cache.`, error);
        }

        phraseCaches.set(lang, cache);
        return cache;
    }

    function scheduleCacheWrite(lang) {
        dirtyCaches.add(lang);
        if (cacheWriteTimer) return;
        cacheWriteTimer = window.setTimeout(flushCaches, 80);
    }

    function flushCaches() {
        if (cacheWriteTimer) window.clearTimeout(cacheWriteTimer);
        cacheWriteTimer = null;

        dirtyCaches.forEach(lang => {
            try {
                localStorage.setItem(`${CACHE_PREFIX}${lang}`, JSON.stringify(cacheFor(lang)));
            } catch (error) {
                console.warn(`[i18n] Unable to save ${CACHE_PREFIX}${lang}.`, error);
            }
        });
        dirtyCaches.clear();
    }

    function hasLetters(text) {
        try {
            return /\p{L}/u.test(text);
        } catch (error) {
            return /[A-Za-z\u0900-\u0D7F]/.test(text);
        }
    }

    function normalizeBrandText(value) {
        return String(value || '')
            .replace(/Telhan\s*Sathi/gi, 'Kisan Setu')
            .replace(/Telhan\s+Partner/gi, 'Kisan Setu Partner')
            .replace(/\bTelhan\b/gi, 'Kisan Setu');
    }

    function containsOtherIndianScript(text, lang) {
        const targetPattern = LANGUAGE_SCRIPT_PATTERNS[lang];
        if (!targetPattern) return false;
        const withoutTarget = String(text || '').replace(new RegExp(targetPattern.source, 'g'), '');
        return INDIAN_SCRIPT_PATTERN.test(withoutTarget);
    }

    function alreadyInTargetLanguage(text, lang) {
        if (!text || !shouldTranslateCandidate(text)) return true;
        if (lang === 'en') return !INDIAN_SCRIPT_PATTERN.test(text);
        const pattern = LANGUAGE_SCRIPT_PATTERNS[lang];
        return Boolean(pattern && pattern.test(text) && !containsOtherIndianScript(text, lang));
    }

    function shouldTranslateCandidate(text) {
        if (!text || !hasLetters(text)) return false;
        if (/^(?:https?:\/\/|www\.|mailto:|tel:)/i.test(text)) return false;
        if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(text)) return false;
        return true;
    }

    function shouldTranslate(text) {
        return shouldTranslateCandidate(text);
    }

    function splitText(text) {
        if (text.length <= MAX_REQUEST_TEXT_LENGTH) return [text];

        const chunks = [];
        let remaining = text;
        while (remaining.length > MAX_REQUEST_TEXT_LENGTH) {
            let breakAt = remaining.lastIndexOf(' ', MAX_REQUEST_TEXT_LENGTH);
            if (breakAt < MAX_REQUEST_TEXT_LENGTH * 0.55) breakAt = MAX_REQUEST_TEXT_LENGTH;
            chunks.push(remaining.slice(0, breakAt));
            remaining = remaining.slice(breakAt);
        }
        if (remaining) chunks.push(remaining);
        return chunks;
    }

    async function fetchTranslation(text, targetLang) {
        const url = `${TRANSLATE_ENDPOINT}?client=gtx&sl=auto&tl=${targetLang}&dt=t&q=${encodeURIComponent(text)}`;
        const controller = typeof AbortController === 'function' ? new AbortController() : null;
        const timeout = controller ? window.setTimeout(() => controller.abort(), 15000) : null;

        try {
            const response = await fetch(url, {
                method: 'GET',
                signal: controller ? controller.signal : undefined,
                credentials: 'omit'
            });
            if (!response.ok) throw new Error(`Google Translate returned ${response.status}`);

            const payload = await response.json();
            if (!Array.isArray(payload) || !Array.isArray(payload[0])) {
                throw new Error('Unexpected Google Translate response');
            }

            const translated = payload[0]
                .map(part => Array.isArray(part) && typeof part[0] === 'string' ? part[0] : '')
                .join('');
            if (!translated) throw new Error('Google Translate returned an empty translation');
            return translated;
        } finally {
            if (timeout) window.clearTimeout(timeout);
        }
    }

    async function fetchCompleteTranslation(text, targetLang) {
        const translatedChunks = [];
        for (const chunk of splitText(text)) {
            translatedChunks.push(await fetchTranslation(chunk, targetLang));
        }
        return translatedChunks.join('');
    }

    function pumpRequestQueue() {
        while (activeRequests < MAX_CONCURRENT_REQUESTS && requestQueue.length) {
            const job = requestQueue.shift();
            activeRequests += 1;

            fetchCompleteTranslation(job.text, job.lang)
                .then(translated => {
                    const cache = cacheFor(job.lang);
                    cache[job.text] = translated;
                    scheduleCacheWrite(job.lang);
                    failedTranslations.delete(job.key);
                    job.resolve(translated);
                })
                .catch(error => {
                    failedTranslations.set(job.key, Date.now());
                    console.warn(`[i18n] Could not translate to ${job.lang}:`, error);
                    job.resolve(job.text);
                })
                .finally(() => {
                    pendingTranslations.delete(job.key);
                    activeRequests -= 1;
                    pumpRequestQueue();
                });
        }
    }

    function getTranslation(text, targetLang) {
        if (!shouldTranslate(text)) return Promise.resolve(text);

        const override = TRANSLATION_OVERRIDES[text] && TRANSLATION_OVERRIDES[text][targetLang];
        if (override) {
            const cache = cacheFor(targetLang);
            cache[text] = override;
            scheduleCacheWrite(targetLang);
            return Promise.resolve(override);
        }

        const cache = cacheFor(targetLang);
        if (Object.prototype.hasOwnProperty.call(cache, text)) return Promise.resolve(cache[text]);

        const key = `${targetLang}\u0000${text}`;
        if (pendingTranslations.has(key)) return pendingTranslations.get(key);

        // Avoid repeatedly hammering the endpoint while the browser is offline.
        const lastFailure = failedTranslations.get(key);
        if (lastFailure && Date.now() - lastFailure < 2500) return Promise.resolve(text);

        const promise = new Promise(resolve => {
            requestQueue.push({ key, text, lang: targetLang, resolve });
            pumpRequestQueue();
        });
        pendingTranslations.set(key, promise);
        return promise;
    }

    function cachedTranslation(text, targetLang) {
        const override = TRANSLATION_OVERRIDES[text] && TRANSLATION_OVERRIDES[text][targetLang];
        if (override) return override;
        const cache = cacheFor(targetLang);
        return Object.prototype.hasOwnProperty.call(cache, text) ? cache[text] : null;
    }

    function isSkipped(node) {
        if (node && node.nodeType === Node.DOCUMENT_FRAGMENT_NODE) return false;
        const element = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
        return !element || Boolean(element.closest(SKIP_SELECTOR)) || element.isContentEditable;
    }

    function whitespaceParts(value) {
        const leading = (value.match(/^\s*/) || [''])[0];
        const trailing = (value.match(/\s*$/) || [''])[0];
        return {
            leading,
            trailing,
            text: value.slice(leading.length, value.length - trailing.length)
        };
    }

    function rememberElementText(element, original) {
        if (!element || !original) return;

        // dataset.originalText is written before translation. WeakMaps retain
        // separate originals for mixed-content elements with several text nodes.
        if (!element.dataset.originalText) element.dataset.originalText = original;
    }

    function originalTextRecord(node, refresh) {
        if (!refresh && originalTextNodes.has(node)) return originalTextNodes.get(node);

        const sourceRaw = node.nodeValue || '';
        const raw = normalizeBrandText(sourceRaw);
        if (sourceRaw !== raw) node.nodeValue = raw;
        const parts = whitespaceParts(raw);
        const record = { raw, ...parts };
        originalTextNodes.set(node, record);
        appliedTextNodes.delete(node);
        rememberElementText(node.parentElement, parts.text);
        return record;
    }

    function applyTextNode(node, record, translated) {
        if (!node.isConnected || originalTextNodes.get(node) !== record) return;
        const nextValue = record.leading + translated + record.trailing;
        if (node.nodeValue !== nextValue) node.nodeValue = nextValue;
        appliedTextNodes.set(node, nextValue);
    }

    function translateTextNode(node, lang, version) {
        if (!node || node.nodeType !== Node.TEXT_NODE || isSkipped(node)) return;

        const record = originalTextRecord(node, false);
        if (!shouldTranslate(record.text) || alreadyInTargetLanguage(record.text, lang)) return;

        const cached = cachedTranslation(record.text, lang);
        if (cached !== null) {
            if (version === languageVersion && lang === activeLanguage) applyTextNode(node, record, cached);
            return;
        }

        getTranslation(record.text, lang).then(translated => {
            if (version !== languageVersion || lang !== activeLanguage) return;
            applyTextNode(node, record, translated);
            if (translated === record.text && !alreadyInTargetLanguage(record.text, lang)) {
                const attempts = textNodeRetryCounts.get(node) || 0;
                if (attempts < 3) {
                    textNodeRetryCounts.set(node, attempts + 1);
                    window.setTimeout(() => {
                        if (node.isConnected && lang === activeLanguage) translateTextNode(node, lang, languageVersion);
                    }, [3200, 7500, 15000][attempts]);
                }
            } else {
                textNodeRetryCounts.delete(node);
            }
        });
    }

    function attributeDatasetKey(attribute) {
        return `original${attribute.replace(/(^|-)([a-z])/g, (match, dash, letter) => letter.toUpperCase())}`;
    }

    function attributeMapFor(store, element) {
        let map = store.get(element);
        if (!map) {
            map = new Map();
            store.set(element, map);
        }
        return map;
    }

    function originalAttribute(element, attribute, refresh) {
        const originals = attributeMapFor(originalAttributes, element);
        if (!refresh && originals.has(attribute)) return originals.get(attribute);

        const sourceValue = element.getAttribute(attribute) || '';
        const value = normalizeBrandText(sourceValue);
        if (sourceValue !== value) element.setAttribute(attribute, value);
        originals.set(attribute, value);
        attributeMapFor(appliedAttributes, element).delete(attribute);

        if (value) {
            const datasetKey = attributeDatasetKey(attribute);
            if (!element.dataset[datasetKey]) element.dataset[datasetKey] = value;
            if (!element.dataset.originalText) element.dataset.originalText = value;
        }
        return value;
    }

    function applyAttribute(element, attribute, original, translated) {
        if (!element.isConnected || originalAttribute(element, attribute, false) !== original) return;
        if (element.getAttribute(attribute) !== translated) element.setAttribute(attribute, translated);
        attributeMapFor(appliedAttributes, element).set(attribute, translated);
    }

    function translateAttribute(element, attribute, lang, version) {
        const original = originalAttribute(element, attribute, false);
        if (!shouldTranslate(original)) return;

        const cached = cachedTranslation(original, lang);
        if (cached !== null) {
            if (version === languageVersion && lang === activeLanguage) {
                applyAttribute(element, attribute, original, cached);
            }
            return;
        }

        getTranslation(original, lang).then(translated => {
            if (version !== languageVersion || lang !== activeLanguage) return;
            applyAttribute(element, attribute, original, translated);
        });
    }

    function sourceForKey(key) {
        const serverTranslations = window.TRANSLATIONS || {};
        const serverValue = serverTranslations[key];
        if (typeof serverValue === 'string' && serverValue.trim()) return serverValue.trim();
        if (serverValue && typeof serverValue === 'object') {
            const value = serverValue.en || serverValue.hi || Object.values(serverValue)[0];
            if (typeof value === 'string' && value.trim()) return value.trim();
        }
        if (SOURCE_FALLBACKS[key]) return SOURCE_FALLBACKS[key];
        return String(key || '').replace(/[_-]+/g, ' ').replace(/\b\w/g, letter => letter.toUpperCase());
    }

    function seedEmptyI18nElement(element) {
        const key = element.getAttribute('data-i18n');
        if (!key || element.textContent.trim() || element.children.length) return;

        const source = element.dataset.originalText || element.getAttribute('data-i18n-default') || sourceForKey(key);
        if (!source) return;
        element.dataset.originalText = source;
        element.textContent = source;
    }

    function seedMappedAttributes(element) {
        const mappings = element.getAttribute('data-i18n-attr');
        if (!mappings) return;

        mappings.split(/[;,]/).forEach(mapping => {
            const separator = mapping.indexOf(':');
            if (separator < 1) return;
            const attribute = mapping.slice(0, separator).trim();
            const key = mapping.slice(separator + 1).trim();
            if (!attribute || element.getAttribute(attribute)) return;
            element.setAttribute(attribute, sourceForKey(key));
        });
    }

    function translateElementAttributes(element, lang, version) {
        if (isSkipped(element)) return;
        seedEmptyI18nElement(element);
        seedMappedAttributes(element);

        TRANSLATABLE_ATTRIBUTES.forEach(attribute => {
            if (element.hasAttribute(attribute)) translateAttribute(element, attribute, lang, version);
        });

        if (element.tagName === 'INPUT' && /^(?:button|submit|reset)$/i.test(element.type) && element.value) {
            translateAttribute(element, 'value', lang, version);
        }
    }

    function scan(root, lang, version) {
        if (!root || isSkipped(root)) return;

        if (root.nodeType === Node.TEXT_NODE) {
            translateTextNode(root, lang, version);
            return;
        }
        if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_FRAGMENT_NODE) return;

        if (root.nodeType === Node.ELEMENT_NODE) translateElementAttributes(root, lang, version);

        const walker = document.createTreeWalker(
            root,
            NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT,
            {
                acceptNode(node) {
                    if (isSkipped(node)) return NodeFilter.FILTER_REJECT;
                    return NodeFilter.FILTER_ACCEPT;
                }
            }
        );

        let node = walker.nextNode();
        while (node) {
            if (node.nodeType === Node.ELEMENT_NODE) translateElementAttributes(node, lang, version);
            else translateTextNode(node, lang, version);
            node = walker.nextNode();
        }
    }

    function translateTitle(lang, version) {
        if (!document.title) return;
        const html = document.documentElement;
        const original = normalizeBrandText(html.dataset.originalTitle || document.title);
        html.dataset.originalTitle = original;

        const brandPattern = /(?:AgriNexa|à¤•à¤¿à¤¸à¤¾à¤¨ à¤¸à¥‡à¤¤à¥)/i;
        const hasBrand = brandPattern.test(original);
        const titleSource = hasBrand ? original.replace(brandPattern, '').replace(/^\s*[-|â€“â€”:]\s*/, '') : original;
        const applyTitle = translated => {
            if (version !== languageVersion || lang !== activeLanguage) return;
            if (!hasBrand) {
                document.title = translated;
                return;
            }
            const brand = 'AgriNexa';
            document.title = titleSource ? `${brand} | ${translated}` : brand;
        };

        const cached = cachedTranslation(titleSource, lang);
        if (cached !== null) {
            applyTitle(cached);
            return;
        }

        getTranslation(titleSource, lang).then(applyTitle);
    }

    function languageFromControl(control) {
        if (!control) return null;
        const direct = (control.dataset.lang || control.value || '').toLowerCase();
        if (isSupportedLanguage(direct)) return direct;

        const href = control.getAttribute && (control.getAttribute('href') || '');
        const match = href.match(/\/set[_-]language\/([a-z]{2})(?:[/?#]|$)/i);
        return match && isSupportedLanguage(match[1]) ? match[1].toLowerCase() : null;
    }

    function updateLanguageControls(lang) {
        document.querySelectorAll('.agri-lang-menu, .agri-lang-item, [data-language-label]').forEach(element => {
            element.setAttribute('translate', 'no');
            element.classList.add('notranslate');
        });

        document.querySelectorAll('[data-language-label]').forEach(label => {
            label.textContent = SUPPORTED_LANGUAGES[lang].name;
        });

        document.querySelectorAll('.agri-lang-item, [data-lang], a[href*="/set_language/"], a[href*="/set-language/"]').forEach(item => {
            const itemLang = languageFromControl(item);
            if (!itemLang) return;
            const active = itemLang === lang;
            item.classList.toggle('active', active);
            if (active) item.setAttribute('aria-current', 'true');
            else item.removeAttribute('aria-current');
        });

        document.querySelectorAll('select[data-language-selector], #language-selector, #lang-select, select[name="language"]').forEach(select => {
            if (Array.from(select.options).some(option => option.value === lang)) select.value = lang;
        });
    }

    function applyServerKeyTranslations() {
        const translations = window.TRANSLATIONS || {};
        document.querySelectorAll('[data-i18n]').forEach(element => {
            const key = element.getAttribute('data-i18n');
            const local = LOCAL_UI_TRANSLATIONS[key];
            const translated = (local && local[activeLanguage]) || translations[key];
            if (typeof translated !== 'string' || !translated.trim() || element.children.length) return;
            element.textContent = translated;
            const targetPattern = LANGUAGE_SCRIPT_PATTERNS[activeLanguage];
            const isTargetLanguage = activeLanguage === 'en'
                ? !INDIAN_SCRIPT_PATTERN.test(translated)
                : Boolean(targetPattern && targetPattern.test(translated));
            if (isTargetLanguage) {
                element.setAttribute('data-i18n-resolved', 'true');
                element.setAttribute('translate', 'no');
                element.classList.add('notranslate');
            } else {
                element.removeAttribute('data-i18n-resolved');
                element.removeAttribute('translate');
                element.classList.remove('notranslate');
            }
        });

        document.querySelectorAll('[data-i18n-attr]').forEach(element => {
            const mappings = element.getAttribute('data-i18n-attr') || '';
            mappings.split(/[;,]/).forEach(mapping => {
                const separator = mapping.indexOf(':');
                if (separator < 1) return;
                const attribute = mapping.slice(0, separator).trim();
                const key = mapping.slice(separator + 1).trim();
                const translated = translations[key];
                if (attribute && typeof translated === 'string' && translated.trim()) {
                    element.setAttribute(attribute, translated);
                }
            });
        });
    }

    function protectAlreadyLocalizedText(lang) {
        const pattern = LANGUAGE_SCRIPT_PATTERNS[lang];
        if (!pattern || !document.body) return;

        document.querySelectorAll('[data-i18n-auto-protected="true"]').forEach(element => {
            element.removeAttribute('data-i18n-auto-protected');
            if (!element.hasAttribute('data-i18n-resolved')) {
                element.removeAttribute('translate');
                element.classList.remove('notranslate');
            }
        });

        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        let node = walker.nextNode();
        while (node) {
            const parent = node.parentElement;
            const ownText = (node.nodeValue || '').trim();
            const completeText = parent ? (parent.textContent || '').trim() : '';
            const containsForeignScript = containsOtherIndianScript(completeText, lang);
            const hasSeveralTextNodes = parent && Array.from(parent.childNodes).filter(child =>
                child.nodeType === Node.TEXT_NODE && shouldTranslateCandidate((child.nodeValue || '').trim())
            ).length > 1;
            if (parent && ownText && pattern.test(ownText) && !containsForeignScript && !hasSeveralTextNodes &&
                    !parent.closest('script,style,textarea,.agri-lang-menu') && !parent.hasAttribute('data-i18n-resolved')) {
                parent.setAttribute('translate', 'no');
                parent.classList.add('notranslate');
                parent.setAttribute('data-i18n-auto-protected', 'true');
            }
            node = walker.nextNode();
        }
    }

    function translateDocument(lang) {
        const requested = isSupportedLanguage(lang) ? String(lang).toLowerCase() : activeLanguage;
        activeLanguage = requested;
        window.CURRENT_LANG = requested;
        document.documentElement.lang = requested;
        const version = ++languageVersion;

        updateLanguageControls(requested);
        applyServerKeyTranslations();
        protectAlreadyLocalizedText(requested);
        translateTitle(requested, version);
        if (document.body) scan(document.body, requested, version);
        return requested;
    }

    function setLanguage(lang, notify) {
        const requested = isSupportedLanguage(lang) ? String(lang).toLowerCase() : DEFAULT_LANG;
        saveLanguage(requested);
        translateDocument(requested);

        document.querySelectorAll('.agri-lang-menu').forEach(menu => {
            menu.classList.remove('show', 'active');
            menu.style.display = '';
        });

        if (notify !== false) {
            document.dispatchEvent(new CustomEvent('languagechange', {
                detail: { language: requested }
            }));
        }
        return requested;
    }

    function handleCharacterMutation(node) {
        const applied = appliedTextNodes.get(node);
        if (applied === node.nodeValue) return;
        originalTextRecord(node, true);
        queuedRoots.add(node);
    }

    function handleAttributeMutation(element, attribute) {
        if (TRANSLATABLE_ATTRIBUTES.includes(attribute) || attribute === 'value') {
            const applied = attributeMapFor(appliedAttributes, element).get(attribute);
            if (applied === element.getAttribute(attribute)) return;
            originalAttribute(element, attribute, true);
        }
        queuedRoots.add(element);
    }

    function flushMutations() {
        mutationTimer = null;
        const version = languageVersion;
        const lang = activeLanguage;
        const roots = Array.from(queuedRoots);
        queuedRoots.clear();
        roots.forEach(root => {
            if (root.isConnected !== false) scan(root, lang, version);
        });
        updateLanguageControls(lang);
    }

    function startObserver() {
        if (!window.MutationObserver || !document.body || observer) return;

        observer = new MutationObserver(mutations => {
            mutations.forEach(mutation => {
                if (mutation.type === 'childList') {
                    mutation.addedNodes.forEach(node => queuedRoots.add(node));
                } else if (mutation.type === 'characterData') {
                    handleCharacterMutation(mutation.target);
                } else if (mutation.type === 'attributes') {
                    handleAttributeMutation(mutation.target, mutation.attributeName);
                }
            });

            if (!mutationTimer && queuedRoots.size) mutationTimer = window.setTimeout(flushMutations, 20);
        });

        observer.observe(document.body, {
            childList: true,
            subtree: true,
            characterData: true,
            attributes: true,
            attributeFilter: OBSERVED_ATTRIBUTES
        });
    }

    function init() {
        activeLanguage = readStoredLanguage();
        saveLanguage(activeLanguage);
        setGoogleTranslateCookie(activeLanguage);
        translateDocument(activeLanguage);
        startObserver();
        loadServerTranslations(activeLanguage);
        installGoogleTranslateFallback();
    }

    window.translateDynamicContent = function (root) {
        const target = root && root.nodeType ? root : document.body;
        if (!target) return;
        target.querySelectorAll?.('[data-i18n-auto-protected="true"]').forEach(element => {
            element.removeAttribute('data-i18n-auto-protected');
            element.removeAttribute('translate');
            element.classList.remove('notranslate');
        });
        scan(target, activeLanguage, languageVersion);
        window.setTimeout(() => {
            if (target.isConnected !== false) scan(target, activeLanguage, languageVersion);
        }, 2800);
    };

    window.getAppLanguage = function () {
        return activeLanguage || readStoredLanguage();
    };

    window.setAppLanguage = function (lang) {
        return setLanguage(lang, true);
    };

    window.changeLanguage = async function (lang) {
        const requested = isSupportedLanguage(lang) ? String(lang).toLowerCase() : DEFAULT_LANG;
        saveLanguage(requested);
        setGoogleTranslateCookie(requested);
        setLanguage(requested, true);

        await syncServerLanguage(requested);
        window.location.reload();
        return requested;
    };

    window.translateDocument = function (lang) {
        return translateDocument(lang || activeLanguage || readStoredLanguage());
    };

    window.t = function (key, fallback) {
        const serverTranslations = window.TRANSLATIONS || {};
        return serverTranslations[key] || fallback || SOURCE_FALLBACKS[key] || sourceForKey(key);
    };

    window.AgriNexaI18n = Object.freeze({
        automatic: true,
        languages: SUPPORTED_LANGUAGES,
        getLanguage: window.getAppLanguage,
        setLanguage: window.setAppLanguage,
        translate: window.translateDocument,
        translateText: (text, lang) => getTranslation(String(text || '').trim(), lang || activeLanguage),
        flushCache: flushCaches
    });
    // Compatibility aliases for older templates; new code uses AgriNexaI18n.
    window.TelhanI18n = window.AgriNexaI18n;
    window.telhanTranslate = window.AgriNexaI18n;

    document.addEventListener('click', event => {
        const control = event.target.closest('.agri-lang-item, [data-lang], a[href*="/set_language/"], a[href*="/set-language/"]');
        const lang = languageFromControl(control);
        if (!lang) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        window.changeLanguage(lang);
    }, true);

    document.addEventListener('change', event => {
        const control = event.target.closest('select[data-language-selector], #language-selector, #lang-select, select[name="language"]');
        const lang = languageFromControl(control);
        if (lang) window.changeLanguage(lang);
    });

    window.addEventListener('storage', event => {
        if ((event.key === STORAGE_KEY || event.key === LEGACY_STORAGE_KEY) && isSupportedLanguage(event.newValue)) {
            setLanguage(event.newValue, true);
        }
    });
    window.addEventListener('pagehide', flushCaches);

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init, { once: true });
    } else {
        init();
    }
})();

