/** Frontend-only virtual routes for views that have no Flask endpoint. */
(function () {
    'use strict';

    const routes = {
        'help-support': {
            path: '/help-support',
            titleKey: 'help_title',
            introKey: 'help_intro',
            body: `
                <style>
                    .support-grid{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(280px,.75fr);gap:1rem;align-items:start}.support-panel{padding:1.5rem}.support-panel-heading{display:flex;align-items:center;gap:.65rem;margin:0 0 1rem;font-size:1.15rem;color:#0f172a}.support-faq{border:1px solid var(--agri-border);border-radius:12px;background:#fff;overflow:hidden}.support-faq+.support-faq{margin-top:.7rem}.support-faq summary{display:flex;align-items:center;justify-content:space-between;gap:1rem;padding:1rem 1.1rem;cursor:pointer;font-weight:700;color:#1e293b;list-style:none}.support-faq summary::-webkit-details-marker{display:none}.support-faq summary:after{content:'+';font-size:1.2rem;color:#2d6a4f}.support-faq[open] summary:after{content:'âˆ’'}.support-faq p{margin:0;padding:0 1.1rem 1.1rem;color:#64748b;line-height:1.65;font-size:.9rem}.support-contact-card{border:1px solid #d1fae5;border-radius:14px;padding:1.1rem;background:#f8fffb;margin-bottom:.85rem}.support-contact-label{font-size:.75rem;text-transform:uppercase;letter-spacing:.08em;color:#64748b;font-weight:700}.support-contact-value{display:block;margin:.35rem 0;color:#1b4332;font-size:1.05rem;font-weight:800}.support-contact-meta{color:#64748b;font-size:.82rem}.support-action{width:100%;display:flex;align-items:center;justify-content:center;gap:.5rem;margin-top:.7rem;padding:.75rem 1rem;border-radius:10px;border:1px solid #2d6a4f;background:#2d6a4f;color:#fff;font-weight:700;cursor:pointer}.support-action.secondary{background:#fff;color:#1e3a5f;border-color:#cbd5e1}.support-ticket-form{margin-top:.8rem;padding-top:.8rem;border-top:1px solid #e2e8f0}.support-ticket-form input,.support-ticket-form textarea{width:100%;margin-top:.55rem;padding:.7rem .8rem;border:1px solid #cbd5e1;border-radius:8px;font:inherit}.support-ticket-form textarea{min-height:90px;resize:vertical}@media(max-width:800px){.support-grid{grid-template-columns:1fr}}
                </style>
                <div class="support-grid">
                    <section class="agri-card support-panel" aria-labelledby="support-faq-title">
                        <h2 id="support-faq-title" class="support-panel-heading"><i data-lucide="circle-help"></i><span data-i18n="common_questions">General Questions</span></h2>
                        <details class="support-faq"><summary>What is AgriNexa?</summary><p>AgriNexa is an integrated platform connecting oilseed farmers directly with verified buyers through digital mandi auctions, transparent bidding and AI-powered agricultural advisory.</p></details>
                        <details class="support-faq"><summary>How does the Live Bidding / Auction system work?</summary><p>Farmers list harvest lots with a base price, quality grade and crop photos. Verified buyers submit bids in real time, and farmers can review and accept the best offer without middlemen.</p></details>
                        <details class="support-faq"><summary>How do I receive government subsidies and scheme benefits?</summary><p>Open Subsidies &amp; Schemes to review eligible central and state oilseed missions, including NMEO-OP, view benefit details and track your applications.</p></details>
                        <details class="support-faq"><summary>How does IoT &amp; Weather Advisory help my farm?</summary><p>Local rain alerts, soil-moisture monitoring and crop disease detection help you plan field work, protect crops and improve yield.</p></details>
                    </section>
                    <aside class="agri-card support-panel" aria-labelledby="support-contact-title">
                        <h2 id="support-contact-title" class="support-panel-heading"><i data-lucide="headphones"></i><span data-i18n="contact_support">Contact Support</span></h2>
                        <div class="support-contact-card"><span class="support-contact-label">Toll-free Kisan Helpline</span><span class="support-contact-value">1800-XXX-KISAN</span><span class="support-contact-meta">Mondayâ€“Saturday Â· 6 AMâ€“10 PM</span></div>
                        <button type="button" class="support-action" onclick="toggleSahayakChat('I need help with AgriNexa')"><i data-lucide="message-circle"></i>Chat with Sahayak Support</button>
                        <button type="button" class="support-action secondary" aria-expanded="false" onclick="const form=document.getElementById('support-ticket-form');form.hidden=!form.hidden;this.setAttribute('aria-expanded',String(!form.hidden));"><i data-lucide="clipboard-plus"></i>APMC Field Officer escalation</button>
                        <form id="support-ticket-form" class="support-ticket-form" hidden onsubmit="event.preventDefault();alertBox('Please call 1800-XXX-KISAN to submit this escalation to an APMC Field Officer.');">
                            <label>District<input name="support_district" autocomplete="address-level2" required></label>
                            <label>Mobile number<input name="support_mobile" inputmode="tel" maxlength="10" required></label>
                            <label>Issue<textarea name="support_issue" required></textarea></label>
                            <button type="submit" class="support-action">Prepare escalation request</button>
                        </form>
                    </aside>
                </div>`
        }
    };

    function render(routeName, pushState) {
        const route = routes[routeName];
        const canvas = document.getElementById('agri-main-canvas');
        if (!route || !canvas) return false;

        if (pushState && location.pathname !== route.path) {
            history.pushState({ clientRoute: routeName }, '', route.path);
        }

        canvas.innerHTML = `
            <section style="max-width: 1100px; margin: 0 auto;">
                <div class="agri-card" style="padding: 1.5rem; margin-bottom: 1rem; background: var(--agri-primary-dark); color: white;">
                    <h1 style="font-size: 1.75rem; margin-bottom: .35rem;" data-i18n="${route.titleKey}"></h1>
                    <p style="opacity: .9;" data-i18n="${route.introKey}"></p>
                </div>
                ${route.body}
            </section>`;

        document.querySelectorAll('.sidebar-item').forEach(item => item.classList.remove('active'));
        const active = document.querySelector(`[data-client-route="${routeName}"]`);
        if (active) active.classList.add('active');
        if (window.translateDocument) window.translateDocument();
        if (window.refreshLucideIcons) window.refreshLucideIcons();
        return true;
    }

    document.addEventListener('click', event => {
        const link = event.target.closest('[data-client-route]');
        if (!link) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        render(link.dataset.clientRoute, true);
    }, true);

    window.addEventListener('popstate', event => {
        const routeName = event.state && event.state.clientRoute;
        if (!routeName || !render(routeName, false)) location.reload();
    });
})();

