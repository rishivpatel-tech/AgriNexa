/**
 * Weather AI Recommendation System - Frontend Logic
 * Handles loading, displaying, and interacting with AI-powered weather recommendations
 */

class WeatherAIManager {
    constructor() {
        this.farmerName = '';
        this.currentRecommendations = null;
        this.weatherForecast = null;
        this.cacheExpiresAt = null;
        this.chatContext = [];
        this.isLoadingChat = false;
        
        this.initializeElements();
        this.attachEventListeners();
        this.loadRecommendations();
        this.liveWeatherTimer = window.setInterval(() => this.loadLiveForecast(), 5 * 60 * 1000);
    }

    initializeElements() {
        // Main elements
        this.locationText = document.getElementById('locationText');
        this.farmerNameEl = document.getElementById('farmerName');
        this.recommendationsSection = document.getElementById('recommendationsSection');
        this.forecastCards = document.getElementById('forecastCards');
        this.currentWeatherMini = document.getElementById('currentWeatherMini');
        this.weatherProviderEl = document.getElementById('weatherProvider');
        this.refreshBtn = document.getElementById('refreshBtn');
        this.toggleForecast = document.getElementById('toggleForecast');

        // Chat elements
        this.chatWidget = document.getElementById('chatWidget');
        this.chatMessages = document.getElementById('chatMessages');
        this.chatInput = document.getElementById('chatInput');
        this.sendBtn = document.getElementById('sendBtn');
        this.chatMinimize = document.getElementById('chatMinimize');
        this.chatToggle = document.getElementById('chatToggle');
    }

    attachEventListeners() {
        this.refreshBtn?.addEventListener('click', () => this.handleRefresh());
        this.sendBtn?.addEventListener('click', () => this.handleSendMessage());
        this.chatInput?.addEventListener('keypress', (e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                this.handleSendMessage();
            }
        });
        this.chatMinimize?.addEventListener('click', () => this.minimizeChat());
        this.chatToggle?.addEventListener('click', () => this.maximizeChat());
        this.toggleForecast?.addEventListener('click', () => this.toggleForecastVisibility());
        document.addEventListener('languagechange', () => {
            this.renderRecommendations();
            this.renderForecast();
        });
        
        // Add click listeners to recommendation cards
        document.addEventListener('click', (e) => {
            const card = e.target.closest('.recommendation-card');
            if (card) {
                const detailType = card.dataset.detailType;
                if (detailType) {
                    e.preventDefault();
                    window.location.href = `/weather/details/${detailType}`;
                }
            }
        });
    }

    /**
     * Load recommendations from API
     */
    async loadRecommendations() {
        this.showLoading('recommendationsSection', this.tr('generating_ai_rec', 'Loading current farm advisory...'));

        // Render current weather immediately; AI recommendations may take longer.
        const forecastRequest = this.loadLiveForecast();
        const recommendationController = new AbortController();
        const recommendationTimeout = window.setTimeout(() => recommendationController.abort(), 10000);
        try {
            const response = await fetch('/weather/api/recommendations', {
                method: 'GET',
                credentials: 'same-origin',
                signal: recommendationController.signal
            });
            const data = response.ok ? await response.json() : null;

            if (data?.success) {
                this.currentRecommendations = data.recommendations;
                this.cacheExpiresAt = new Date(data.expires_at);
                sessionStorage.setItem('recommendations', JSON.stringify(data.recommendations));
                this.renderRecommendations();
            } else {
                await forecastRequest;
                this.renderLocalWeatherAdvisory();
            }
        } catch (error) {
            console.warn('AI advisory unavailable; using live-weather advisory.', error);
            await forecastRequest;
            this.renderLocalWeatherAdvisory();
        } finally {
            window.clearTimeout(recommendationTimeout);
        }
    }

    async loadLiveForecast() {
        try {
            let data;
            try {
                data = await this.loadForecastForProfileLocation();
            } catch (profileLocationError) {
                console.warn('Profile-location forecast unavailable; using the existing forecast endpoint.', profileLocationError);
                const response = await fetch('/weather/api/forecast', {
                    method: 'GET', credentials: 'same-origin', cache: 'no-store'
                });
                if (!response.ok) throw new Error(`Forecast API returned ${response.status}`);
                data = await response.json();
            }
            if (!Array.isArray(data.forecast) || !data.forecast.length) {
                throw new Error('Forecast API returned no days');
            }
            this.currentConditions = data.current || null;
            this.weatherProvider = data.provider || 'Weather service';
            if (this.weatherProviderEl) {
                const providerText = `Updated by ${this.weatherProvider}`;
                if (typeof data.attribution_url === 'string' && data.attribution_url.startsWith('https://')) {
                    this.weatherProviderEl.innerHTML = `<a href="${data.attribution_url}" target="_blank" rel="noopener" style="color:inherit">${providerText}</a>`;
                } else {
                    this.weatherProviderEl.textContent = providerText;
                }
            }
            this.weatherForecast = data.forecast;
            if (this.locationText) this.locationText.textContent = `📍 ${data.location || 'Farm location'}`;
            this.renderForecast();
            this.updateCurrentWeather();
            if (this.currentRecommendations) this.renderRecommendations();
            return true;
        } catch (error) {
            console.warn('Live forecast temporarily unavailable.', error);
            if (!this.weatherForecast && this.forecastCards) {
                this.forecastCards.innerHTML = '<p class="forecast-status">Live weather is reconnecting…</p>';
            }
            return false;
        }
    }

    normalizeLocationText(value) {
        return String(value || '')
            .normalize('NFD')
            .replace(/[\u0300-\u036f]/g, '')
            .toLowerCase()
            .replace(/[^a-z0-9]+/g, ' ')
            .trim();
    }

    async loadForecastForProfileLocation() {
        const profileResponse = await fetch('/api/me', {
            method: 'GET', credentials: 'same-origin', cache: 'no-store'
        });
        if (!profileResponse.ok) throw new Error(`Profile API returned ${profileResponse.status}`);
        const profile = await profileResponse.json();

        const displayParts = [profile.village, profile.taluka, profile.district, profile.state]
            .map((value) => String(value || '').trim())
            .filter((value, index, values) => value && values.findIndex((item) => item.toLowerCase() === value.toLowerCase()) === index);
        const locationLabel = displayParts.join(', ') || String(profile.permanent_address || '').trim();
        if (!locationLabel) throw new Error('The farmer profile has no saved location');

        const stateKey = this.normalizeLocationText(profile.state);
        const districtKey = this.normalizeLocationText(profile.district);
        const lookupTerms = [profile.village, profile.taluka, profile.district]
            .map((value) => String(value || '').trim())
            .filter((value, index, values) => value && values.findIndex((item) => item.toLowerCase() === value.toLowerCase()) === index);

        let coordinates = null;
        for (const term of lookupTerms) {
            const geocodeUrl = new URL('https://geocoding-api.open-meteo.com/v1/search');
            geocodeUrl.search = new URLSearchParams({ name: term, count: '10', language: 'en', format: 'json' });
            const geocodeResponse = await fetch(geocodeUrl, { cache: 'no-store' });
            if (!geocodeResponse.ok) continue;
            const geocodeData = await geocodeResponse.json();
            const candidates = Array.isArray(geocodeData.results) ? geocodeData.results : [];
            coordinates = candidates.find((candidate) => {
                const candidateState = this.normalizeLocationText(candidate.admin1);
                const candidateDistrict = this.normalizeLocationText([candidate.name, candidate.admin2, candidate.admin3].filter(Boolean).join(' '));
                const isIndia = !candidate.country_code || String(candidate.country_code).toUpperCase() === 'IN';
                const matchesState = !stateKey || candidateState.includes(stateKey) || stateKey.includes(candidateState);
                const matchesDistrict = !districtKey || candidateDistrict.includes(districtKey);
                return isIndia && matchesState && matchesDistrict;
            }) || null;
            if (coordinates) break;
        }
        if (!coordinates) throw new Error(`Could not geocode the saved profile location: ${locationLabel}`);

        const forecastUrl = new URL('https://api.open-meteo.com/v1/forecast');
        forecastUrl.search = new URLSearchParams({
            latitude: String(coordinates.latitude),
            longitude: String(coordinates.longitude),
            current: 'temperature_2m,apparent_temperature,relative_humidity_2m,precipitation,weather_code,wind_speed_10m',
            daily: 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max',
            wind_speed_unit: 'kmh',
            timezone: 'Asia/Kolkata',
            forecast_days: '7'
        });
        const forecastResponse = await fetch(forecastUrl, { cache: 'no-store' });
        if (!forecastResponse.ok) throw new Error(`Open-Meteo forecast returned ${forecastResponse.status}`);
        const payload = await forecastResponse.json();
        const daily = payload.daily || {};
        const current = payload.current || {};
        const dates = Array.isArray(daily.time) ? daily.time : [];
        if (!dates.length) throw new Error('Open-Meteo returned no forecast days');

        const dailyValue = (name, index, fallback = 0) => {
            const values = Array.isArray(daily[name]) ? daily[name] : [];
            const value = values[index];
            return value == null ? fallback : value;
        };
        return {
            location: locationLabel,
            provider: 'Open-Meteo · profile location',
            attribution_url: 'https://open-meteo.com/',
            current: {
                temperature: current.temperature_2m,
                apparent_temperature: current.apparent_temperature,
                humidity: current.relative_humidity_2m,
                precipitation_mm: current.precipitation,
                wind_kmh: current.wind_speed_10m,
                summary: this.summaryFromWmo(current.weather_code)
            },
            forecast: dates.slice(0, 7).map((date, index) => ({
                date,
                summary: this.summaryFromWmo(dailyValue('weather_code', index)),
                temp_min: dailyValue('temperature_2m_min', index),
                temp_max: dailyValue('temperature_2m_max', index),
                precip_mm: dailyValue('precipitation_sum', index),
                precip_probability: dailyValue('precipitation_probability_max', index),
                wind_kmh: dailyValue('wind_speed_10m_max', index)
            }))
        };
    }

    renderLocalWeatherAdvisory() {
        if (!this.recommendationsSection) return;
        const today = this.weatherForecast?.[0];
        if (!today) {
            this.recommendationsSection.innerHTML = '<div class="recommendation-card"><div class="rec-key-info">Weather advisory is reconnecting…</div></div>';
            return;
        }
        const rain = Number(today.precip_mm || 0);
        const wind = Number(today.wind_kmh || 0);
        const spraySafe = rain === 0 && wind < 12;
        const sprayMessage = spraySafe
            ? 'Clear conditions and low wind support spraying during 6–9 AM or 4–6 PM.'
            : `Delay foliar spraying: expected rainfall is ${rain.toFixed(1)} mm and maximum wind is ${wind.toFixed(1)} km/h.`;
        this.recommendationsSection.innerHTML = this.renderRecommendationCard(
            'Live Weather Advisory',
            spraySafe ? 'rec-seasonal' : 'rec-critical',
            `${today.summary} · ${today.temp_min}°–${today.temp_max}°C`,
            sprayMessage,
            'seasonal'
        );
    }

    renderRecommendations() {
        if (!this.currentRecommendations) return;

        const recs = this.currentRecommendations;
        let html = '';

        // Irrigation Advice
        if (recs.irrigation_advice && Object.keys(recs.irrigation_advice).length > 0) {
            const summary = recs.irrigation_advice.summary || this.tr('irrigation_advice', 'सिंचाई सलाह');
            const needed = recs.irrigation_advice.needed ? this.tr('yes', 'हाँ') : this.tr('no', 'नहीं');
            html += this.renderRecommendationCard(
                `💧 ${this.tr('irrigation_advice', 'सिंचाई सलाह')}`,
                'rec-irrigation',
                `${this.tr('required', 'आवश्यक')}: ${needed}`,
                summary,
                'irrigation'
            );
        }

        // Pest Alerts
        if (recs.pest_alerts && recs.pest_alerts.length > 0) {
            recs.pest_alerts.forEach((pest, idx) => {
                const riskBadge = pest.risk_level ? `<span class="risk-badge ${pest.risk_level}">${this.tr(`risk_${pest.risk_level}`, pest.risk_level.toUpperCase())}</span>` : '';
                const keyInfo = `${pest.pest}`;
                html += this.renderRecommendationCard(
                    `🐛 ${this.tr('pest_control', 'कीट नियंत्रण')}`,
                    'rec-pest',
                    keyInfo,
                    pest.summary || pest.details || keyInfo,
                    'pest',
                    riskBadge
                );
            });
        }

        // Fertilizer Timing
        if (recs.fertilizer_timing && Object.keys(recs.fertilizer_timing).length > 0) {
            const summary = recs.fertilizer_timing.summary || this.tr('fertilizer_timing', 'खाद का समय');
            const nextDay = recs.fertilizer_timing.next_application_day || '3';
            html += this.renderRecommendationCard(
                `🌾 ${this.tr('fertilizer_timing', 'खाद का समय')}`,
                'rec-fertilizer',
                this.tr('apply_on_day', 'दिन {day} को लगाएं').replace('{day}', nextDay),
                summary,
                'fertilizer'
            );
        }

        // Weather Warnings
        if (recs.weather_warnings && recs.weather_warnings.length > 0) {
            recs.weather_warnings.forEach(warning => {
                const summary = warning.summary || warning.condition;
                const keyInfo = warning.condition || this.tr('weather_warning', 'मौसम की चेतावनी');
                html += this.renderRecommendationCard(
                    `⚠️ ${this.tr('weather_warning', 'मौसम चेतावनी')}`,
                    'rec-weather',
                    keyInfo,
                    summary,
                    'weather'
                );
            });
        }

        // Seasonal Insights
        if (recs.seasonal_insights && Object.keys(recs.seasonal_insights).length > 0) {
            const summary = recs.seasonal_insights.summary || this.tr('seasonal_recommendation', 'मौसमी सुझाव');
            html += this.renderRecommendationCard(
                `📈 ${this.tr('seasonal_recommendation', 'मौसमी सुझाव')}`,
                'rec-seasonal',
                summary,
                summary,
                'seasonal'
            );
        }

        // Critical Alerts
        if (recs.critical_alerts && recs.critical_alerts.length > 0) {
            const alert = recs.critical_alerts[0];
            const alertType = alert.type || this.tr('warning', 'चेतावनी');
            const alertSummary = alert.summary || alertType;
            html = `<div class="recommendation-card rec-critical" style="grid-column: 1/-1;">
                <div class="rec-header">
                    <h3 class="rec-title">🚨 ${this.tr('critical_warning', 'गंभीर चेतावनी')}</h3>
                </div>
                <div class="rec-key-info">${alertType}</div>
                <div class="rec-content">${alertSummary}</div>
                <a href="/weather/details/alerts" class="detail-btn">${this.tr('view_details', 'विवरण देखें')} →</a>
            </div>` + html;
        }

        const today = this.weatherForecast?.[0] || {};
        const rain = Number(today.precip_mm || 0);
        const wind = Number(today.wind_kmh || 0);
        const irrigationKey = rain >= 3 ? 'Pause irrigation today' : 'Best window: 6–8 AM';
        const irrigationSummary = rain >= 3
            ? `${rain.toFixed(1)} mm rain is expected. Recheck soil moisture before watering.`
            : 'Water near the root zone early in the morning to reduce evaporation loss.';
        html += this.renderRecommendationCard(
            '💧 Irrigation Window',
            'rec-irrigation',
            irrigationKey,
            irrigationSummary,
            'weather'
        );

        const spraySafe = rain === 0 && wind < 12;
        html += this.renderRecommendationCard(
            '🛡️ Safe Spray Window',
            spraySafe ? 'rec-seasonal' : 'rec-weather',
            spraySafe ? 'Suitable conditions today' : 'Postpone application',
            spraySafe
                ? 'Low rain and wind risk. Spray during 6–9 AM or 4–6 PM.'
                : `Rain ${rain.toFixed(1)} mm · Wind ${wind.toFixed(1)} km/h. Wait for calmer, dry conditions.`,
            'weather'
        );

        this.recommendationsSection.innerHTML = html || this.getEmptyState();
    }

    /**
     * Render individual recommendation card HTML
     */
    renderRecommendationCard(title, className, keyInfo, summary, detailType, badge = '') {
        return `
            <div class="recommendation-card ${className}" data-detail-type="${detailType}" style="cursor: pointer;">
                <div class="rec-header">
                    <h3 class="rec-title">${title}</h3>
                    ${badge}
                </div>
                <div class="rec-key-info">${keyInfo}</div>
                <div class="rec-content">${summary}</div>
                <a href="/weather/details/${detailType}" class="detail-btn">${this.tr('view_details', 'विवरण देखें')} →</a>
            </div>
        `;
    }

    /**
     * Render 7-day weather forecast
     */
    renderForecast() {
        if (!this.weatherForecast || !Array.isArray(this.weatherForecast)) {
            this.forecastCards.innerHTML = `<p>${this.tr('forecast_unavailable', 'पूर्वानुमान डेटा उपलब्ध नहीं है')}</p>`;
            return;
        }

        let html = '';
        for (const day of this.weatherForecast.slice(0, 7)) {
            const date = new Date(day.date);
            const locale = this.getLocale();
            const dateStr = date.toLocaleDateString(locale, { month: 'short', day: '2-digit' });
            const dayStr = date.toLocaleDateString(locale, { weekday: 'short' });
            const emoji = this.getWeatherEmoji(day.summary);

            html += `
                <div class="forecast-card">
                    <div class="forecast-date">${dayStr}</div>
                    <div class="forecast-date" style="font-size: 11px; color: #666;">${dateStr}</div>
                    <div class="forecast-emoji">${emoji}</div>
                    <div class="forecast-temp">${day.temp_min}°-${day.temp_max}°C</div>
                    <div class="forecast-detail">🌧️ ${day.precip_mm} ${this.tr('millimetres_short', 'मिमी')} · ${day.precip_probability ?? 0}%</div>
                    <div class="forecast-detail">💨 ${day.wind_kmh} ${this.tr('km_per_hour_short', 'किमी/घंटा')}</div>
                </div>
            `;
        }

        this.forecastCards.innerHTML = html;
    }

    /**
     * Update current weather in header
     */
    updateCurrentWeather() {
        if (this.weatherForecast && this.weatherForecast.length > 0) {
            const today = this.weatherForecast[0];
            const emoji = this.getWeatherEmoji(today.summary);
            if (this.currentWeatherMini) {
                const currentTemp = this.currentConditions?.temperature ?? today.temp_max;
                const currentWind = this.currentConditions?.wind_kmh ?? today.wind_kmh;
                const currentRain = this.currentConditions?.precipitation_mm ?? today.precip_mm;
                const condition = this.currentConditions?.summary ?? today.summary;
                const feelsLike = this.currentConditions?.apparent_temperature;
                const humidity = this.currentConditions?.humidity;
                const extras = [feelsLike != null ? `Feels ${feelsLike}°C` : '', humidity != null ? `${humidity}% humidity` : ''].filter(Boolean).join(' · ');
                this.currentWeatherMini.innerHTML = `<div>${emoji} <strong>${currentTemp}°C</strong> <small>${condition} · ${currentRain} mm · ${currentWind} km/h${extras ? ` · ${extras}` : ''}</small></div>`;
            }
        }
    }

    /**
     * Get farmer information
     */
    async getFarmerInfo() {
        // We can get this from localStorage or make an API call
        // For now, we'll use the session-stored farmer name
        const farmerName = sessionStorage.getItem('farmerName') || this.tr('farmer', 'किसान');
        if (this.farmerNameEl) this.farmerNameEl.textContent = farmerName;
        if (this.locationText && !this.locationText.textContent.trim()) {
            this.locationText.textContent = '📍 Loading farm location…';
        }
    }

    /**
     * Handle refresh button click
     */
    async handleRefresh() {
        this.refreshBtn.classList.add('loading');
        this.refreshBtn.disabled = true;

        try {
            await this.loadRecommendations();
        } catch (error) {
            console.error('Refresh error:', error);
            this.addChatMessage(this.tr('refresh_error', 'रिफ्रेश में त्रुटि:') + ' ' + error.message, 'assistant');
        } finally {
            this.refreshBtn.classList.remove('loading');
            this.refreshBtn.disabled = false;
            // Ensure loading state is fully cleared
            void this.refreshBtn.offsetWidth; // Force reflow
        }
    }

    /**
     * Handle chat message send
     */
    async handleSendMessage() {
        const question = this.chatInput.value.trim();
        if (!question) return;

        // Add user message to chat
        this.addChatMessage(question, 'user');
        this.chatInput.value = '';
        this.sendBtn.disabled = true;
        this.sendBtn.classList.add('loading');

        // Add typing indicator
        const typingId = 'typing-' + Date.now();
        this.addTypingIndicator(typingId);

        try {
            const response = await fetch('/weather/api/ask-followup', {
                method: 'POST',
                credentials: 'same-origin',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ question })
            });

            const data = await response.json();
            
            // Remove typing indicator
            this.removeTypingIndicator(typingId);

            if (data.success) {
                this.addChatMessage(data.answer, 'assistant');
            } else {
                this.addChatMessage(
                    this.tr('answer_unavailable', 'उत्तर नहीं मिल सका:') + ' ' + (data.error || this.tr('unknown_error', 'अज्ञात त्रुटि')),
                    'assistant'
                );
            }
        } catch (error) {
            console.error('Chat error:', error);
            this.removeTypingIndicator(typingId);
            this.addChatMessage(
                this.tr('chat_error', 'चैट त्रुटि:') + ' ' + error.message,
                'assistant'
            );
        } finally {
            this.sendBtn.disabled = false;
            this.sendBtn.classList.remove('loading');
            this.chatInput.focus();
        }
    }

    /**
     * Add typing indicator
     */
    addTypingIndicator(typingId) {
        const typingEl = document.createElement('div');
        typingEl.id = typingId;
        typingEl.className = 'message assistant typing-indicator';
        typingEl.innerHTML = '<span></span><span></span><span></span>';
        this.chatMessages.appendChild(typingEl);
        this.chatMessages.scrollTop = this.chatMessages.scrollHeight;
    }

    /**
     * Remove typing indicator
     */
    removeTypingIndicator(typingId) {
        const typingEl = document.getElementById(typingId);
        if (typingEl) typingEl.remove();
    }

    /**
     * Add message to chat
     */
    addChatMessage(text, role) {
        const msgEl = document.createElement('div');
        msgEl.className = `message ${role}`;
        msgEl.textContent = text;

        // Remove welcome message if present
        const welcome = this.chatMessages.querySelector('.chat-welcome');
        if (welcome) welcome.remove();

        this.chatMessages.appendChild(msgEl);
        this.chatMessages.scrollTop = this.chatMessages.scrollHeight;

        this.chatContext.push({ role, content: text });
    }



    /**
     * Minimize chat
     */
    minimizeChat() {
        this.chatWidget.style.display = 'none';
        this.chatToggle.style.display = 'block';
    }

    /**
     * Maximize chat
     */
    maximizeChat() {
        this.chatWidget.style.display = 'flex';
        this.chatToggle.style.display = 'none';
        this.chatInput.focus();
    }

    /**
     * Toggle forecast visibility
     */
    toggleForecastVisibility() {
        const cards = document.querySelector('.forecast-cards');
        const isHidden = cards.style.display === 'none';
        
        cards.style.display = isHidden ? 'grid' : 'none';
        this.toggleForecast.classList.toggle('collapsed');
    }

    /**
     * Start cache timer
     */
    startCacheTimer() {
        if (!this.cacheExpiresAt) return;

        const updateTimer = () => {
            const now = new Date();
            const diff = this.cacheExpiresAt - now;

            if (diff <= 0) {
                this.cacheTimer.textContent = `⏰ ${this.tr('cache_expired', 'कैश समाप्त')}`;
                clearInterval(this.timerInterval);
            } else {
                // Show expiry time in 12-hour format
                const expiryTime = new Date(this.cacheExpiresAt);
                const hours = String(expiryTime.getHours() % 12 || 12).padStart(2, '0');
                const minutes = String(expiryTime.getMinutes()).padStart(2, '0');
                const ampm = expiryTime.getHours() >= 12 ? 'PM' : 'AM';
                this.cacheTimer.textContent = `⏰ ${hours}:${minutes} ${ampm}`;
            }
        };

        updateTimer();
        this.timerInterval = setInterval(updateTimer, 60000); // Update every minute
    }

    /**
     * Show loading state
     */
    showLoading(elementId, message) {
        const el = document.getElementById(elementId);
        el.innerHTML = `
            <div class="section-loading">
                <div class="spinner"></div>
                <p>${message}</p>
            </div>
        `;
    }

    /**
     * Show error state
     */
    showError(elementId, message) {
        const el = document.getElementById(elementId);
        el.innerHTML = `
            <div class="section-loading" style="color: #d32f2f;">
                <div style="font-size: 32px; margin-bottom: 12px;">❌</div>
                <p>${message}</p>
            </div>
        `;
    }

    /**
     * Get empty state HTML
     */
    getEmptyState() {
        return `
            <div style="text-align: center; padding: 40px 20px; grid-column: 1/-1;">
                <div style="font-size: 48px; margin-bottom: 12px;">🤔</div>
                <p style="color: #999;">${this.tr('no_recommendations', 'कोई सिफारिशें उपलब्ध नहीं हैं।')}</p>
            </div>
        `;
    }

    /**
     * Get weather emoji based on condition
     */
    getWeatherEmoji(summary) {
        const lower = (summary || '').toLowerCase();
        if (lower.includes('sunny') || lower.includes('clear')) return '☀️';
        if (lower.includes('rain') || lower.includes('rainy')) return '🌧️';
        if (lower.includes('cloudy') || lower.includes('cloud')) return '☁️';
        if (lower.includes('storm') || lower.includes('thunder')) return '⛈️';
        if (lower.includes('snow')) return '❄️';
        if (lower.includes('wind')) return '🌬️';
        if (lower.includes('fog') || lower.includes('foggy')) return '🌫️';
        return '🌤️';
    }

    summaryFromWmo(code) {
        const value = Number(code);
        if (value === 0) return 'Clear';
        if ([1, 2].includes(value)) return 'Partly cloudy';
        if (value === 3) return 'Overcast';
        if ([45, 48].includes(value)) return 'Foggy';
        if ([51, 53, 55, 61, 63, 65, 80, 81, 82].includes(value)) return 'Rainy';
        if ([95, 96, 99].includes(value)) return 'Thunderstorm';
        return 'Cloudy';
    }

    tr(key, fallback) {
        return window.t ? window.t(key, fallback) : fallback;
    }

    getLocale() {
        const lang = window.getAppLanguage ? window.getAppLanguage() : 'hi';
        const locales = { en: 'en-IN', hi: 'hi-IN', gu: 'gu-IN', mr: 'mr-IN', pa: 'pa-IN', bn: 'bn-IN', ta: 'ta-IN', te: 'te-IN', kn: 'kn-IN', ml: 'ml-IN', or: 'or-IN', as: 'as-IN' };
        return locales[lang] || 'en-IN';
    }
}

// Initialize on page load
document.addEventListener('DOMContentLoaded', () => {
    window.weatherAIManager = new WeatherAIManager();
});
