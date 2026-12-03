// Controls player search, recruitment, and team views.
(function () {
    const initialPlayersEl = document.getElementById('initialPlayersData');
    let currentPlayers = [];
    try {
        currentPlayers = JSON.parse((initialPlayersEl && initialPlayersEl.textContent) || '[]');
    } catch (e) {
        currentPlayers = [];
    }

    const teamSummaryEl = document.getElementById('initialTeamSummaryData');
    let teamContext = { league_code: null, league_name: null, user_team_name: null, summary: null };
    try {
        if (teamSummaryEl && teamSummaryEl.textContent) {
            teamContext = JSON.parse(teamSummaryEl.textContent) || teamContext;
        }
    } catch (e) {
        // Ignore parse errors
    }

    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

    const DEFAULT_MIN_CONTRACT_LABEL = '$1.0M';
    const DEFAULT_MIN_CONTRACT_AMOUNT = 1000000;
    let activeFilter = 'all';
    let selectedPlayerId = currentPlayers.length > 0 ? currentPlayers[0].id : null;
    let isRecruitingPlayer = false;
    const SHORTLIST_STORAGE_KEY = 'callups_scout_shortlist_v1';
    const shortlist = new Map();
    try {
        const saved = JSON.parse(localStorage.getItem(SHORTLIST_STORAGE_KEY) || '[]');
        if (Array.isArray(saved)) {
            saved.forEach(p => {
                if (p && p.id) shortlist.set(p.id, p);
            });
        }
    } catch (e) {
        // Ignore storage parse errors
    }

    // Handles persist shortlist.
    function persistShortlist() {
        try {
            localStorage.setItem(SHORTLIST_STORAGE_KEY, JSON.stringify(Array.from(shortlist.values())));
        } catch (e) {
            // Ignore storage quota errors
        }
    }

    const searchForm = document.getElementById('playerSearchForm');
    if (!searchForm) return;
    const searchInput = document.getElementById('playerSearchInput');
    const clearSearchBtn = document.getElementById('clearSearchBtn');
    const searchSubmitBtn = document.getElementById('searchSubmitBtn');
    const searchBtnText = document.getElementById('searchBtnText');
    const searchSpinner = document.getElementById('searchSpinner');
    const errorBanner = document.getElementById('searchErrorBanner');
    const recruitFeedbackBanner = document.getElementById('recruitFeedbackBanner');
    const resultsSection = document.getElementById('scoutingResultsSection');
    const spotlightCard = document.getElementById('playerSpotlightCard');
    const bentoGrid = document.getElementById('playersBentoGrid');
    const resultsCountBadge = document.getElementById('resultsCountBadge');
    const emptyResultsCard = document.getElementById('emptyResultsCard');
    const emptyQueryText = document.getElementById('emptyQueryText');
    const filterButtons = document.querySelectorAll('#positionFilters .filter-pill');
    const quickChips = document.querySelectorAll('.quick-chip');

    const shortlistTray = document.getElementById('shortlistTray');
    const shortlistCounterBadge = document.getElementById('shortlistCounterBadge');
    const shortlistCountText = document.getElementById('shortlistCountText');
    const shortlistSubCount = document.getElementById('shortlistSubCount');

    // Handles escape html.
    function escapeHtml(value) {
        if (value === null || value === undefined) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    // Handles get position meta.
    function getPositionMeta(position) {
        const pos = (position || 'Unknown').trim();
        const lower = pos.toLowerCase();
        if (lower.includes('attack') || lower.includes('forward') || lower.includes('striker') || lower === 'att') {
            return { label: pos, code: 'ATT', slotCode: 'ATT', theme: 'pos-attacker', accent: '#ff453a' };
        }
        if (lower.includes('midfield') || lower === 'mid') {
            return { label: pos, code: 'MID', slotCode: 'MID', theme: 'pos-midfielder', accent: '#30d158' };
        }
        if (lower.includes('defend') || lower.includes('back') || lower === 'def') {
            return { label: pos, code: 'DEF', slotCode: 'DEF', theme: 'pos-defender', accent: '#2997ff' };
        }
        if (lower.includes('goal') || lower.includes('keeper') || lower === 'gk') {
            return { label: pos, code: 'GK', slotCode: 'GK', theme: 'pos-goalkeeper', accent: '#ffd60a' };
        }
        return { label: pos || 'Midfielder', code: 'MID', slotCode: 'MID', theme: 'pos-default', accent: '#bf5af2' };
    }

    // Handles get initials.
    function getInitials(player) {
        const first = (player.firstname || '').trim();
        const last = (player.lastname || '').trim();
        if (first && last) return (first[0] + last[0]).toUpperCase();
        const name = (player.name || 'P').trim();
        return name.slice(0, 2).toUpperCase();
    }

    // Handles get full name.
    function getFullName(player) {
        const parts = [player.firstname, player.lastname].filter(Boolean).join(' ').trim();
        return parts || player.name || 'Unknown Player';
    }

    // Handles show recruit feedback.
    function showRecruitFeedback(htmlMessage, variant = 'success') {
        if (!recruitFeedbackBanner) return;
        const cls = variant === 'error'
            ? 'auth-alert auth-alert-danger'
            : 'auth-alert auth-alert-success';
        recruitFeedbackBanner.className = cls;
        recruitFeedbackBanner.innerHTML = htmlMessage;
        recruitFeedbackBanner.style.display = 'block';
        recruitFeedbackBanner.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    // Handles sync budget banner dom.
    function syncBudgetBannerDom() {
        const summary = (teamContext && teamContext.summary) || null;
        if (!summary) return;

        const remEl = document.getElementById('playersRemainingBudgetVal');
        const spentSubEl = document.getElementById('playersSpentSubText');
        const filledEl = document.getElementById('playersFilledCountVal');
        const openSubEl = document.getElementById('playersOpenSlotsSubText');
        const posBreakEl = document.getElementById('playersPosBreakdownText');
        const openPosEl = document.getElementById('playersOpenPosPillsText');

        if (remEl && summary.remaining_budget_label) {
            remEl.textContent = summary.remaining_budget_label;
            const minContract = Number(summary.min_contract_value || summary.placeholder_contract_value || DEFAULT_MIN_CONTRACT_AMOUNT);
            remEl.style.color = (Number(summary.remaining_budget || 0) >= minContract)
                ? '#5ef27e'
                : '#ff6961';
        }
        if (spentSubEl) {
            spentSubEl.textContent = `of ${summary.max_budget_label} Max (${summary.spent_budget_label} spent)`;
        }
        if (filledEl) {
            const signedTotal = summary.signed_squad_count != null ? summary.signed_squad_count : summary.drafted_count;
            const totalCap = summary.total_squad_slots || summary.total_slots;
            filledEl.textContent = `${signedTotal} / ${totalCap}`;
        }
        if (openSubEl) {
            const xiCount = Number(summary.drafted_count || 0);
            const benchCount = Number(summary.bench_count || 0);
            const taxiCount = Number(summary.taxi_count || 0);
            openSubEl.textContent = `XI ${xiCount}/11 • Bench ${benchCount}/5 • Taxi ${taxiCount}/3`;
        }
        if (posBreakEl && summary.counts_by_pos) {
            const c = summary.counts_by_pos;
            posBreakEl.textContent = `ATT ${c.ATT || 0}/3 • MID ${c.MID || 0}/3 • DEF ${c.DEF || 0}/4 • GK ${c.GK || 0}/1`;
        }
        if (openPosEl) {
            const openList = summary.open_positions || [];
            const openBench = Number(summary.open_bench_slots || 0);
            const openTaxi = Number(summary.open_taxi_slots || 0);
            if (openList.length > 0) {
                openPosEl.textContent = `Open XI: ${openList.join(', ')} • Bench ${openBench} • Taxi ${openTaxi}`;
            } else if (openBench > 0) {
                openPosEl.textContent = `XI full • ${openBench} Bench + ${openTaxi} Taxi open`;
            } else if (openTaxi > 0) {
                openPosEl.textContent = `XI & Bench full • ${openTaxi} Taxi open`;
            } else {
                openPosEl.textContent = 'All 19 squad slots full';
            }
        }
    }

    // Handles get recruit action state.
    function getRecruitActionState(player) {
        const posMeta = getPositionMeta(player.pos_code || player.position);
        const reqCost = Number(player.contract_value || DEFAULT_MIN_CONTRACT_AMOUNT);
        const contractLabel = player.contract_label || DEFAULT_MIN_CONTRACT_LABEL;
        const summary = (teamContext && teamContext.summary) || null;

        if (!teamContext || !teamContext.league_code || !summary) {
            return {
                disabled: true,
                label: 'Create League First',
                stateClass: 'is-locked',
                title: 'Create or select a league to recruit players.',
            };
        }

        const takenMap = summary.league_taken_players || {};
        const takenEntry = takenMap[String(player.id)];
        if (takenEntry) {
            if (takenEntry.is_user) {
                return {
                    disabled: true,
                    label: '✓ On Your Squad',
                    stateClass: 'is-signed-user',
                    title: 'This player is already on your squad.',
                };
            }
            return {
                disabled: true,
                label: `Signed (${takenEntry.team_name})`,
                stateClass: 'is-locked',
                title: `Already on ${takenEntry.team_name} in this league.`,
            };
        }

        if (!summary.draft_complete) {
            return {
                disabled: true,
                label: 'Complete Draft First',
                stateClass: 'is-locked',
                title: 'Finish your league draft in the Draft Room before recruiting in the Players tab.',
            };
        }

        const openSet = new Set(summary.open_positions || []);
        const openBench = Number(summary.open_bench_slots != null ? summary.open_bench_slots : 5);
        const openTaxi = Number(summary.open_taxi_slots != null ? summary.open_taxi_slots : 3);
        const hasXiSlot = openSet.has(posMeta.slotCode);
        if (!hasXiSlot && openBench <= 0 && openTaxi <= 0) {
            return {
                disabled: true,
                label: 'Squad Full',
                stateClass: 'is-locked',
                title: 'Your Starting XI, Bench, and Taxi Squad are all full.',
            };
        }

        if (Number(summary.remaining_budget || 0) < reqCost) {
            return {
                disabled: true,
                label: `Over Budget (${contractLabel})`,
                stateClass: 'is-locked',
                title: `Insufficient budget: ${summary.remaining_budget_label || '$0.0M'} left, ${contractLabel} contract required.`,
            };
        }

        if (isRecruitingPlayer) {
            return {
                disabled: true,
                label: 'Recruiting...',
                stateClass: 'is-locked',
                title: 'Submitting player signing...',
            };
        }

        const targetBucket = hasXiSlot ? `${posMeta.slotCode} slot` : (openBench > 0 ? 'Bench' : 'Taxi Squad');
        const labelPrefix = hasXiSlot ? 'Recruit' : (openBench > 0 ? 'Recruit (Bench)' : 'Recruit (Taxi)');
        return {
            disabled: false,
            label: `${labelPrefix} • ${contractLabel}`,
            stateClass: 'is-ready',
            title: `Sign to an open ${targetBucket} for ${contractLabel}`,
        };
    }

    // Handles recruit player.
    async function recruitPlayer(player) {
        if (!player || isRecruitingPlayer) return;
        if (!teamContext || !teamContext.league_code) {
            showRecruitFeedback('Please create or select an active league before recruiting players.', 'error');
            return;
        }

        isRecruitingPlayer = true;
        if (currentPlayers.length > 0) {
            renderGrid();
        }
        renderShortlistTray();

        try {
            const response = await fetch('/api/players/recruit', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken,
                },
                body: JSON.stringify({
                    league_code: teamContext.league_code,
                    player: player,
                }),
            });
            const data = await response.json();
            if (data.team_summary) {
                teamContext.summary = data.team_summary;
                syncBudgetBannerDom();
            }

            if (!response.ok || data.error) {
                showRecruitFeedback(escapeHtml(data.error || 'Could not recruit player.'), 'error');
            } else if (data.recruited_player) {
                const rp = data.recruited_player;
                const remLabel = (teamContext.summary && teamContext.summary.remaining_budget_label) || '';
                showRecruitFeedback(
                    `<strong>Recruited ${escapeHtml(rp.name)}</strong> into slot <strong>${escapeHtml(data.slot_filled || rp.pos_code)}</strong> for <strong>${escapeHtml(rp.contract_label || DEFAULT_MIN_CONTRACT_LABEL)}</strong>! Remaining budget: <strong>${escapeHtml(remLabel)}</strong>. <a href="/team" style="text-decoration: underline; font-weight: 700; margin-left: 0.35rem;">View Starting XI &rarr;</a>`,
                    'success'
                );
            }
        } catch (err) {
            showRecruitFeedback('Network error while recruiting player. Please try again.', 'error');
        } finally {
            isRecruitingPlayer = false;
            if (currentPlayers.length > 0) {
                renderGrid();
            }
            renderShortlistTray();
        }
    }

    // Handles render spotlight.
    function renderSpotlight(player) {
        if (!player) {
            spotlightCard.innerHTML = '';
            return;
        }
        const posMeta = getPositionMeta(player.pos_code || player.position);
        const fullName = getFullName(player);
        const displayName = player.name || fullName;
        const isPinned = shortlist.has(player.id);
        const ageDisplay = player.age ? `${player.age} yrs` : 'N/A';
        const natDisplay = player.nationality || 'International';
        const contractDisplay = player.contract_label || DEFAULT_MIN_CONTRACT_LABEL;
        const recruitState = getRecruitActionState(player);

        spotlightCard.className = `spotlight-dossier-card ${posMeta.theme}`;
        spotlightCard.innerHTML = `
            <div class="spotlight-ambient-orb"></div>
            <div class="spotlight-inner">
                <div class="spotlight-avatar-col">
                    <div class="spotlight-avatar-ring ${posMeta.theme}">
                        ${player.photo
                            ? `<img src="${escapeHtml(player.photo)}" alt="${escapeHtml(displayName)}" class="spotlight-photo" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                               <div class="spotlight-avatar-fallback" style="display:none;">${escapeHtml(getInitials(player))}</div>`
                            : `<div class="spotlight-avatar-fallback">${escapeHtml(getInitials(player))}</div>`
                        }
                        <span class="spotlight-pos-code ${posMeta.theme}">${escapeHtml(posMeta.code)}</span>
                    </div>
                </div>

                <div class="spotlight-info-col">
                    <div class="spotlight-top-meta">
                        <span class="spotlight-dossier-tag">ACTIVE SCOUTING DOSSIER</span>
                        <span class="spotlight-id-pill">Contract: ${escapeHtml(contractDisplay)}</span>
                    </div>

                    <h2 class="spotlight-player-name">${escapeHtml(displayName)}</h2>
                    <p class="spotlight-legal-name">Full Registry Name: <strong>${escapeHtml(fullName)}</strong></p>

                    <div class="spotlight-metrics-grid">
                        <div class="spotlight-metric-box">
                            <span class="metric-label">Tactical Role</span>
                            <span class="metric-value ${posMeta.theme}-text">${escapeHtml(posMeta.label)}</span>
                        </div>
                        <div class="spotlight-metric-box">
                            <span class="metric-label">Nationality</span>
                            <span class="metric-value">${escapeHtml(natDisplay)}</span>
                        </div>
                        <div class="spotlight-metric-box">
                            <span class="metric-label">Player Age</span>
                            <span class="metric-value">${escapeHtml(ageDisplay)}</span>
                        </div>
                    </div>
                </div>

                <div class="spotlight-action-col">
                    <button
                        type="button"
                        class="btn-recruit-spotlight ${recruitState.stateClass}"
                        data-recruit-spotlight-id="${escapeHtml(player.id)}"
                        title="${escapeHtml(recruitState.title)}"
                        ${recruitState.disabled ? 'disabled' : ''}
                    >
                        ${escapeHtml(recruitState.label)}
                    </button>
                    <button type="button" class="btn-callup-spotlight ${isPinned ? 'is-pinned' : ''}" data-callup-id="${escapeHtml(player.id)}">
                        ${isPinned ? '✓ Watchlisted' : '+ Watchlist'}
                    </button>
                    <span class="spotlight-hint">Click any card below to switch dossier</span>
                </div>
            </div>
        `;

        const recruitBtn = spotlightCard.querySelector('[data-recruit-spotlight-id]');
        if (recruitBtn) {
            recruitBtn.addEventListener('click', () => recruitPlayer(player));
        }

        const btn = spotlightCard.querySelector('[data-callup-id]');
        if (btn) {
            btn.addEventListener('click', () => toggleShortlist(player));
        }
    }

    // Handles render grid.
    function renderGrid() {
        const filtered = currentPlayers.filter(p => {
            if (activeFilter === 'all') return true;
            return (p.position || '').toLowerCase() === activeFilter.toLowerCase();
        });

        resultsCountBadge.textContent = `${filtered.length} ${filtered.length === 1 ? 'Profile' : 'Profiles'}`;

        if (filtered.length === 0) {
            bentoGrid.innerHTML = `
                <div class="bento-card text-center" style="grid-column: 1 / -1; padding: 2.5rem;">
                    <h3>No ${escapeHtml(activeFilter)}s in this search</h3>
                    <p style="margin-top: 0.4rem;">Switch the position filter above to view all ${currentPlayers.length} scouted profiles.</p>
                </div>
            `;
            return;
        }

        // Ensure selectedPlayerId is valid
        const activePlayer = filtered.find(p => p.id === selectedPlayerId) || filtered[0];
        selectedPlayerId = activePlayer ? activePlayer.id : null;
        renderSpotlight(activePlayer);

        bentoGrid.innerHTML = filtered.map(player => {
            const posMeta = getPositionMeta(player.pos_code || player.position);
            const fullName = getFullName(player);
            const displayName = player.name || fullName;
            const isSelected = player.id === selectedPlayerId;
            const isPinned = shortlist.has(player.id);
            const contractDisplay = player.contract_label || DEFAULT_MIN_CONTRACT_LABEL;
            const recruitState = getRecruitActionState(player);

            return `
                <article class="player-bento-card ${posMeta.theme} ${isSelected ? 'is-selected' : ''}" data-player-id="${escapeHtml(player.id)}">
                    <div class="player-card-glow"></div>

                    <div class="player-card-top">
                        <span class="pos-badge ${posMeta.theme}">
                            <span class="pos-dot"></span>
                            ${escapeHtml(posMeta.label)}
                        </span>
                        <button type="button" class="card-pin-btn ${isPinned ? 'is-pinned' : ''}" data-pin-id="${escapeHtml(player.id)}" title="${isPinned ? 'Remove from Watchlist' : 'Pin to Watchlist'}">
                            ${isPinned ? '✓' : '+'}
                        </button>
                    </div>

                    <div class="player-card-identity">
                        <div class="player-avatar-wrap ${posMeta.theme}">
                            ${player.photo
                                ? `<img src="${escapeHtml(player.photo)}" alt="${escapeHtml(displayName)}" class="player-avatar-img" loading="lazy" onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';">
                                   <div class="player-avatar-initials" style="display:none;">${escapeHtml(getInitials(player))}</div>`
                                : `<div class="player-avatar-initials">${escapeHtml(getInitials(player))}</div>`
                            }
                        </div>
                        <div class="player-name-block">
                            <h4 class="player-card-name">${escapeHtml(displayName)}</h4>
                            <p class="player-card-fullname">${escapeHtml(fullName)}</p>
                        </div>
                    </div>

                    <div class="player-micro-bento">
                        <div class="micro-stat">
                            <span class="micro-label">NATION</span>
                            <span class="micro-val" title="${escapeHtml(player.nationality || 'N/A')}">${escapeHtml(player.nationality || '—')}</span>
                        </div>
                        <div class="micro-stat">
                            <span class="micro-label">AGE</span>
                            <span class="micro-val">${player.age ? escapeHtml(player.age) : '—'}</span>
                        </div>
                        <div class="micro-stat">
                            <span class="micro-label">CONTRACT</span>
                            <span class="micro-val" style="color: #5ef27e;">${escapeHtml(contractDisplay)}</span>
                        </div>
                    </div>

                    <button
                        type="button"
                        class="btn-recruit-card ${recruitState.stateClass}"
                        data-recruit-card-id="${escapeHtml(player.id)}"
                        title="${escapeHtml(recruitState.title)}"
                        ${recruitState.disabled ? 'disabled' : ''}
                    >
                        ${escapeHtml(recruitState.label)}
                    </button>
                </article>
            `;
        }).join('');

        // Attach card listeners
        bentoGrid.querySelectorAll('.player-bento-card').forEach(card => {
            card.addEventListener('click', (e) => {
                if (e.target.closest('[data-pin-id]') || e.target.closest('[data-recruit-card-id]')) return;
                const id = Number(card.getAttribute('data-player-id'));
                const found = currentPlayers.find(p => p.id === id);
                if (found) {
                    selectedPlayerId = found.id;
                    bentoGrid.querySelectorAll('.player-bento-card').forEach(c => c.classList.remove('is-selected'));
                    card.classList.add('is-selected');
                    renderSpotlight(found);
                    spotlightCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
                }
            });
        });

        bentoGrid.querySelectorAll('[data-pin-id]').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const id = Number(btn.getAttribute('data-pin-id'));
                const found = currentPlayers.find(p => p.id === id);
                if (found) toggleShortlist(found);
            });
        });

        bentoGrid.querySelectorAll('[data-recruit-card-id]').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const id = Number(btn.getAttribute('data-recruit-card-id'));
                const found = currentPlayers.find(p => p.id === id);
                if (found) recruitPlayer(found);
            });
        });
    }

    // Handles toggle shortlist.
    function toggleShortlist(player) {
        if (!player || !player.id) return;
        if (shortlist.has(player.id)) {
            shortlist.delete(player.id);
        } else {
            shortlist.set(player.id, player);
        }
        persistShortlist();
        renderShortlistTray();
        if (currentPlayers.length > 0) {
            renderGrid();
        }
    }

    // Handles render shortlist tray.
    function renderShortlistTray() {
        const count = shortlist.size;
        if (shortlistSubCount) {
            shortlistSubCount.textContent = `${count} ${count === 1 ? 'Player' : 'Players'} Pinned`;
        }
        if (shortlistCounterBadge && shortlistCountText) {
            if (count > 0) {
                shortlistCounterBadge.style.display = 'inline-flex';
                shortlistCountText.textContent = `${count} Call-${count === 1 ? 'Up' : 'Ups'}`;
            } else {
                shortlistCounterBadge.style.display = 'none';
            }
        }

        if (!shortlistTray) return;

        if (count === 0) {
            shortlistTray.innerHTML = `
                <div class="shortlist-empty">
                    Search above and click <strong>+ Watchlist</strong> on any player profile to pin them here.
                </div>
            `;
            return;
        }

        shortlistTray.innerHTML = Array.from(shortlist.values()).map(p => {
            const rState = getRecruitActionState(p);
            const showQuickRecruit = !rState.disabled;
            return `
                <div class="shortlist-chip">
                    ${p.photo ? `<img src="${escapeHtml(p.photo)}" alt="${escapeHtml(p.name)}" class="shortlist-chip-img">` : ''}
                    <span class="shortlist-chip-name">${escapeHtml(p.name || getFullName(p))}</span>
                    ${showQuickRecruit
                        ? `<button type="button" class="shortlist-chip-recruit" data-shortlist-recruit-id="${escapeHtml(p.id)}" title="${escapeHtml(rState.title)}">Recruit</button>`
                        : ''
                    }
                    <button type="button" class="shortlist-chip-remove" data-remove-id="${escapeHtml(p.id)}" title="Remove">&times;</button>
                </div>
            `;
        }).join('');

        shortlistTray.querySelectorAll('[data-shortlist-recruit-id]').forEach(btn => {
            btn.addEventListener('click', () => {
                const id = Number(btn.getAttribute('data-shortlist-recruit-id'));
                const pObj = shortlist.get(id);
                if (pObj) recruitPlayer(pObj);
            });
        });

        shortlistTray.querySelectorAll('[data-remove-id]').forEach(btn => {
            btn.addEventListener('click', () => {
                const id = Number(btn.getAttribute('data-remove-id'));
                shortlist.delete(id);
                persistShortlist();
                renderShortlistTray();
                if (currentPlayers.length > 0) {
                    renderGrid();
                }
            });
        });
    }

    // Handles execute player search.
    async function executePlayerSearch(query) {
        const trimmed = (query || '').trim();
        errorBanner.style.display = 'none';

        if (trimmed.length < 3) {
            errorBanner.textContent = 'API-Football requires at least 3 characters to search.';
            errorBanner.style.display = 'block';
            return;
        }

        searchSubmitBtn.disabled = true;
        searchBtnText.textContent = 'Scouting...';
        searchSpinner.style.display = 'inline-block';

        try {
            const response = await fetch(`/api/players/search?q=${encodeURIComponent(trimmed)}`, {
                headers: { 'Accept': 'application/json' }
            });
            const data = await response.json();

            if (!response.ok || data.error) {
                throw new Error(data.error || 'Unable to fetch player profiles.');
            }

            currentPlayers = Array.isArray(data.players) ? data.players : [];
            activeFilter = 'all';
            filterButtons.forEach(b => b.classList.toggle('active', b.getAttribute('data-pos') === 'all'));

            // Update URL cleanly without reloading
            const newUrl = new URL(window.location.href);
            newUrl.searchParams.set('q', trimmed);
            window.history.replaceState({}, '', newUrl);

            if (currentPlayers.length === 0) {
                resultsSection.style.display = 'none';
                emptyQueryText.textContent = trimmed;
                emptyResultsCard.style.display = 'flex';
            } else {
                emptyResultsCard.style.display = 'none';
                resultsSection.style.display = 'block';
                selectedPlayerId = currentPlayers[0].id;
                renderGrid();
            }
        } catch (err) {
            errorBanner.textContent = err.message || 'An unexpected error occurred while searching.';
            errorBanner.style.display = 'block';
        } finally {
            searchSubmitBtn.disabled = false;
            searchBtnText.textContent = 'Scout Player';
            searchSpinner.style.display = 'none';
        }
    }

    searchForm.addEventListener('submit', (e) => {
        e.preventDefault();
        executePlayerSearch(searchInput.value);
    });

    searchInput.addEventListener('input', () => {
        clearSearchBtn.style.display = searchInput.value.trim().length > 0 ? 'inline-flex' : 'none';
    });

    clearSearchBtn.addEventListener('click', () => {
        searchInput.value = '';
        clearSearchBtn.style.display = 'none';
        errorBanner.style.display = 'none';
        searchInput.focus();
    });

    quickChips.forEach(chip => {
        chip.addEventListener('click', () => {
            const q = chip.getAttribute('data-query');
            searchInput.value = q;
            clearSearchBtn.style.display = 'inline-flex';
            executePlayerSearch(q);
        });
    });

    filterButtons.forEach(btn => {
        btn.addEventListener('click', () => {
            activeFilter = btn.getAttribute('data-pos');
            filterButtons.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            renderGrid();
        });
    });

    renderShortlistTray();

    // Initial render if server passed players
    if (currentPlayers.length > 0) {
        resultsSection.style.display = 'block';
        renderGrid();
    }
})();
