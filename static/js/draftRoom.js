(function () {
    const payloadEl = document.getElementById('initialDraftPayload');
    if (!payloadEl) return;

    let draftState = null;
    try {
        draftState = JSON.parse(payloadEl.textContent || '{}');
    } catch (err) {
        console.error('Failed to parse initialDraftPayload:', err);
        return;
    }

    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute('content') : '';

    // UI Filter & View State
    let selectedPosFilter = 'ALL';
    let selectedLeagueFilter = 'ALL';
    let searchQuery = '';
    let selectedRoundView = (draftState.status && draftState.status.current_round) || 1;
    let selectedRosterTeamId = 'user';
    let isSubmittingPick = false;

    // Watchlist queue (seeded from top available players across chosen leagues)
    const watchlistIds = [];
    const watchlistStorageKey = `callups_watchlist_${(draftState.league && draftState.league.code) || 'default'}`;

    function initWatchlist() {
        try {
            const saved = JSON.parse(localStorage.getItem(watchlistStorageKey) || 'null');
            if (Array.isArray(saved) && saved.length > 0) {
                saved.forEach(id => {
                    const numId = Number(id);
                    if (!watchlistIds.includes(numId)) watchlistIds.push(numId);
                });
                return;
            }
        } catch (e) {
            // ignore storage errors
        }
        const avail = (draftState && draftState.available_players) || [];
        // Seed 3 top players across different chosen leagues/positions
        const seenLeagues = new Set();
        for (const p of avail) {
            if (watchlistIds.length >= 3) break;
            if (!seenLeagues.has(p.league_id) || (draftState.league.chosen_leagues || []).length <= 1) {
                watchlistIds.push(Number(p.id));
                seenLeagues.add(p.league_id);
            }
        }
        for (const p of avail) {
            if (watchlistIds.length >= 3) break;
            if (!watchlistIds.includes(Number(p.id))) {
                watchlistIds.push(Number(p.id));
            }
        }
    }

    function saveWatchlist() {
        try {
            localStorage.setItem(watchlistStorageKey, JSON.stringify(watchlistIds));
        } catch (e) {
            // ignore storage errors
        }
    }

    // Countdown timer (90s per pick)
    let remainingSeconds = 90;
    let timerInterval = null;

    function formatClock(sec) {
        const m = Math.floor(sec / 60);
        const s = sec % 60;
        return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    }

    function resetTimer() {
        remainingSeconds = 90;
        const clockEl = document.getElementById('draftClockReadout');
        if (clockEl) {
            clockEl.textContent = draftState.status.is_complete ? 'DONE' : formatClock(remainingSeconds);
        }
    }

    function startTimer() {
        if (timerInterval) clearInterval(timerInterval);
        resetTimer();
        timerInterval = setInterval(() => {
            if (!draftState || !draftState.status || draftState.status.is_complete) {
                const clockEl = document.getElementById('draftClockReadout');
                if (clockEl) clockEl.textContent = 'DONE';
                return;
            }
            if (remainingSeconds > 0) {
                remainingSeconds -= 1;
                const clockEl = document.getElementById('draftClockReadout');
                if (clockEl) clockEl.textContent = formatClock(remainingSeconds);
            } else if (!isSubmittingPick) {
                submitDraftPick({ auto: true });
            }
        }, 1000);
    }

    function escapeHtml(value) {
        if (value === null || value === undefined) return '';
        return String(value)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    function getPosBadgeClass(posCode) {
        switch (posCode) {
            case 'ATT':
                return 'pos-attacker';
            case 'MID':
                return 'pos-midfielder';
            case 'DEF':
                return 'pos-defender';
            case 'GK':
                return 'pos-goalkeeper';
            default:
                return 'pos-neutral';
        }
    }

    function showBanner(message, type = 'info') {
        const banner = document.getElementById('draftAlertBanner');
        if (!banner) return;
        banner.className = `draft-alert-banner ${type === 'error' ? 'draft-alert-error' : 'draft-alert-info'}`;
        banner.innerHTML = message;
        banner.style.display = 'block';
    }

    function getBoardRowsForRound(roundNum) {
        const teams = (draftState.league && draftState.league.teams) || [];
        const totalTeams = teams.length;
        const currIdx = draftState.status.current_pick_index;
        const isComplete = draftState.status.is_complete;
        const picksByOverall = new Map();
        ((draftState.all_picks) || []).forEach(pk => {
            picksByOverall.set(Number(pk.overall_pick), pk);
        });

        const roundStartIdx = (roundNum - 1) * totalTeams;
        const rows = [];
        for (let offset = 0; offset < totalTeams; offset++) {
            const pIdx = roundStartIdx + offset;
            const pickInRound = offset + 1;
            const tm = (roundNum % 2 === 1) ? teams[offset] : teams[totalTeams - 1 - offset];
            const pickLabel = `${roundNum}.${String(pickInRound).padStart(2, '0')}`;
            const completedPick = picksByOverall.get(pIdx + 1) || null;

            let rowStatus = 'queued';
            let statusText = 'Queued';
            if (completedPick) {
                rowStatus = 'completed';
                statusText = 'Locked In';
            } else if (pIdx === currIdx && !isComplete) {
                rowStatus = 'active';
                statusText = 'On The Clock';
            } else if (pIdx === currIdx + 1 && !isComplete) {
                rowStatus = 'next';
                statusText = 'Up Next';
            } else if (offset === totalTeams - 1) {
                rowStatus = 'queued';
                statusText = 'Snake Turn';
            }

            rows.push({
                overall_pick: pIdx + 1,
                round: roundNum,
                pick_in_round: pickInRound,
                pick_label: pickLabel,
                team: tm,
                pick: completedPick,
                row_status: rowStatus,
                status_text: statusText,
            });
        }
        return rows;
    }

    function renderStatusTable() {
        const st = draftState.status;
        const badgeCell = document.getElementById('statusTurnBadgeCell');
        const roundPickEl = document.getElementById('statusRoundPickText');
        const overallPickEl = document.getElementById('statusOverallPickText');
        const avatarEl = document.getElementById('statusOnClockAvatar');
        const nameEl = document.getElementById('statusOnClockName');
        const managerEl = document.getElementById('statusOnClockManager');
        const upNextNameEl = document.getElementById('statusUpNextName');
        const upNextSubEl = document.getElementById('statusUpNextSub');
        const autoBtn = document.getElementById('autoDraftBestBtn');

        if (badgeCell) {
            if (st.is_complete) {
                badgeCell.innerHTML = '<span class="card-tag tag-blue">Draft Complete</span>';
            } else if (st.on_the_clock && st.on_the_clock.is_user) {
                badgeCell.innerHTML = '<span class="card-tag tag-green">Your Turn</span>';
            } else {
                badgeCell.innerHTML = '<span class="card-tag tag-purple">Bot Picking</span>';
            }
        }
        if (roundPickEl) {
            roundPickEl.textContent = st.is_complete
                ? `All ${st.total_rounds} Rounds Complete`
                : `Round ${st.current_round} • Pick ${st.pick_in_round}`;
        }
        if (overallPickEl) {
            overallPickEl.textContent = `Overall Pick #${st.overall_pick} of ${st.total_picks}`;
        }
        if (st.on_the_clock) {
            if (avatarEl) {
                avatarEl.textContent = st.on_the_clock.avatar || 'YOU';
                avatarEl.className = `manager-avatar ${st.on_the_clock.is_user ? 'you-avatar' : ''}`;
            }
            if (nameEl) nameEl.textContent = st.on_the_clock.name;
            if (managerEl) {
                managerEl.textContent = `${st.on_the_clock.manager}${st.on_the_clock.is_user ? ' (You)' : ''}`;
            }
        }
        if (st.up_next && !st.is_complete) {
            if (upNextNameEl) upNextNameEl.textContent = `${st.up_next.manager} — ${st.up_next.name}`;
            if (upNextSubEl) upNextSubEl.textContent = `Pick ${st.next_pick_label} (Snake)`;
        } else {
            if (upNextNameEl) upNextNameEl.textContent = st.is_complete ? 'All Squads Locked' : 'Final Pick';
            if (upNextSubEl) upNextSubEl.textContent = 'End of Draft';
        }
        if (autoBtn) {
            autoBtn.disabled = Boolean(st.is_complete || isSubmittingPick);
        }
    }

    function renderDraftBoard() {
        const boardTag = document.getElementById('boardRoundTag');
        if (boardTag) {
            boardTag.textContent = `Round ${selectedRoundView} Board`;
        }
        document.querySelectorAll('#roundSelectorGroup .round-pill').forEach(btn => {
            const r = Number(btn.getAttribute('data-round'));
            btn.classList.toggle('active', r === selectedRoundView);
        });

        const tbody = document.getElementById('draftBoardTableBody');
        if (!tbody) return;

        const rows = getBoardRowsForRound(selectedRoundView);

        tbody.innerHTML = rows.map(row => {
            const rowClass = row.row_status === 'completed'
                ? 'row-completed'
                : (row.row_status === 'active' ? 'row-active-clock' : '');
            const avatarClass = row.team && row.team.is_user ? 'manager-avatar you-avatar' : 'manager-avatar';

            let playerCells = '';
            if (row.pick && row.pick.player) {
                const pl = row.pick.player;
                playerCells = `
                    <td class="player-picked-cell">
                        <div>${escapeHtml(pl.name)}</div>
                        <div class="table-sub-text">${escapeHtml(pl.role || pl.position)}</div>
                    </td>
                    <td><span class="status-pill status-locked">Locked In</span></td>
                `;
            } else if (row.row_status === 'active') {
                playerCells = `
                    <td class="player-selecting-cell">Selecting Player...</td>
                    <td><span class="status-pill status-clock">On The Clock</span></td>
                `;
            } else {
                playerCells = `
                    <td class="table-sub-text">Waiting...</td>
                    <td><span class="status-pill status-queued">${escapeHtml(row.status_text)}</span></td>
                `;
            }

            return `
                <tr class="${rowClass}">
                    <td class="pick-num-cell">${escapeHtml(row.pick_label)}</td>
                    <td>
                        <div class="manager-cell">
                            <span class="${avatarClass}">${escapeHtml(row.team.avatar)}</span>
                            <div>
                                <div class="table-main-text">${escapeHtml(row.team.name)}</div>
                                <div class="table-sub-text">${escapeHtml(row.team.manager)}</div>
                            </div>
                        </div>
                    </td>
                    ${playerCells}
                </tr>
            `;
        }).join('');
    }

    function renderAvailablePlayers() {
        const tbody = document.getElementById('availablePlayersTableBody');
        const countEl = document.getElementById('availableCountText');
        if (!tbody) return;

        const avail = draftState.available_players || [];
        const openUserPositions = new Set((draftState.status && draftState.status.open_user_positions) || []);
        const isDraftComplete = Boolean(draftState.status && draftState.status.is_complete);

        // Remove any already-drafted players from watchlist
        const availIds = new Set(avail.map(p => Number(p.id)));
        for (let i = watchlistIds.length - 1; i >= 0; i--) {
            if (!availIds.has(Number(watchlistIds[i]))) {
                watchlistIds.splice(i, 1);
            }
        }
        saveWatchlist();

        const query = (searchQuery || '').trim().toLowerCase();
        const filtered = avail.filter(p => {
            if (selectedPosFilter !== 'ALL' && p.pos_code !== selectedPosFilter) {
                return false;
            }
            if (selectedLeagueFilter !== 'ALL' && String(p.league_id) !== String(selectedLeagueFilter)) {
                return false;
            }
            if (query) {
                const hay = `${p.name || ''} ${p.role || ''} ${p.nationality || ''} ${p.league_name || ''} ${p.league_country || ''}`.toLowerCase();
                if (!hay.includes(query)) return false;
            }
            return true;
        });

        if (countEl) {
            countEl.textContent = String(filtered.length);
        }

        if (filtered.length === 0) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="8" class="text-center" style="padding: 2rem; color: var(--apple-muted);">
                        No available players match the active filters. Try selecting "All Chosen Leagues" or another position filter.
                    </td>
                </tr>
            `;
            return;
        }

        tbody.innerHTML = filtered.map(p => {
            const posFull = !openUserPositions.has(p.pos_code);
            const isPinned = watchlistIds.includes(Number(p.id));
            const disableDraft = isDraftComplete || isSubmittingPick || posFull;
            const draftLabel = isDraftComplete ? 'Done' : (posFull ? `${p.pos_code} Full` : 'Draft');

            return `
                <tr>
                    <td class="rank-cell">#${escapeHtml(p.rank)}</td>
                    <td>
                        <div class="table-main-text">${escapeHtml(p.name)}</div>
                        <div class="table-sub-text">${escapeHtml(p.role || p.position)}</div>
                    </td>
                    <td><span class="pos-badge ${getPosBadgeClass(p.pos_code)}">${escapeHtml(p.pos_code)}</span></td>
                    <td>${escapeHtml(p.age)}</td>
                    <td>${escapeHtml(p.nationality)}</td>
                    <td><span class="league-pool-tag">${escapeHtml(p.league_label)}</span></td>
                    <td class="pts-cell">${Number(p.proj_pts || 0).toFixed(1)}</td>
                    <td>
                        <div class="action-btns-cell">
                            <button
                                type="button"
                                class="btn-pin-queue ${isPinned ? 'active' : ''}"
                                data-pin-player-id="${escapeHtml(p.id)}"
                                title="${isPinned ? 'Remove from Watchlist Queue' : 'Pin to Watchlist Queue'}"
                            >
                                ${isPinned ? '★' : '+'}
                            </button>
                            <button
                                type="button"
                                class="btn-draft-action ${disableDraft ? 'is-disabled' : ''}"
                                data-draft-player-id="${escapeHtml(p.id)}"
                                ${disableDraft ? 'disabled' : ''}
                            >
                                ${escapeHtml(draftLabel)}
                            </button>
                        </div>
                    </td>
                </tr>
            `;
        }).join('');

        tbody.querySelectorAll('[data-draft-player-id]').forEach(btn => {
            btn.addEventListener('click', () => {
                const pid = Number(btn.getAttribute('data-draft-player-id'));
                submitDraftPick({ player_id: pid });
            });
        });

        tbody.querySelectorAll('[data-pin-player-id]').forEach(btn => {
            btn.addEventListener('click', () => {
                const pid = Number(btn.getAttribute('data-pin-player-id'));
                const idx = watchlistIds.indexOf(pid);
                if (idx >= 0) {
                    watchlistIds.splice(idx, 1);
                } else {
                    watchlistIds.push(pid);
                }
                saveWatchlist();
                renderAvailablePlayers();
                renderWatchlist();
            });
        });
    }

    function renderRosterTable() {
        const tbody = document.getElementById('rosterSlotsTableBody');
        const ownerTag = document.getElementById('rosterOwnerTag');
        const headingTitle = document.getElementById('rosterHeadingTitle');
        const filledSubtitle = document.getElementById('rosterFilledSubtitle');
        if (!tbody) return;

        const teams = (draftState.league && draftState.league.teams) || [];
        const activeTeam = teams.find(t => String(t.id) === String(selectedRosterTeamId)) || teams[0];
        const slots = (draftState.rosters && draftState.rosters[selectedRosterTeamId]) || [];
        const filledCount = slots.filter(s => s.player !== null).length;

        if (activeTeam) {
            if (ownerTag) {
                ownerTag.textContent = activeTeam.is_user ? 'Your Squad' : `${activeTeam.manager} Squad`;
                ownerTag.className = `card-tag ${activeTeam.is_user ? 'tag-blue' : 'tag-purple'}`;
            }
            if (headingTitle) {
                headingTitle.textContent = activeTeam.name;
            }
        }
        if (filledSubtitle) {
            const leaguesCount = ((draftState.league && draftState.league.chosen_leagues) || []).length;
            filledSubtitle.textContent = `${filledCount} of ${slots.length} Starting XI slots filled • Eligible across ${leaguesCount} chosen ${leaguesCount === 1 ? 'league' : 'leagues'}.`;
        }

        tbody.innerHTML = slots.map(slotEntry => {
            const badgeCls = getPosBadgeClass(slotEntry.pos_code);
            if (slotEntry.player) {
                const pl = slotEntry.player;
                return `
                    <tr>
                        <td><span class="pos-badge ${badgeCls}">${escapeHtml(slotEntry.slot)}</span></td>
                        <td>
                            <div class="table-main-text">${escapeHtml(pl.name)}</div>
                            <div class="table-sub-text">${escapeHtml(pl.league_label)}</div>
                        </td>
                        <td class="pick-num-cell">${escapeHtml(slotEntry.pick_label || ('R' + slotEntry.round))}</td>
                        <td><span class="slot-dot-filled" title="Locked In"></span></td>
                    </tr>
                `;
            }
            return `
                <tr>
                    <td><span class="pos-badge ${badgeCls}">${escapeHtml(slotEntry.slot)}</span></td>
                    <td class="empty-slot-text">Open Slot</td>
                    <td>—</td>
                    <td><span class="slot-dot-open" title="Open Slot"></span></td>
                </tr>
            `;
        }).join('');
    }

    function renderWatchlist() {
        const tbody = document.getElementById('watchlistQueueTableBody');
        if (!tbody) return;

        const availMap = new Map(((draftState.available_players) || []).map(p => [Number(p.id), p]));
        const openUserPositions = new Set((draftState.status && draftState.status.open_user_positions) || []);
        const isDraftComplete = Boolean(draftState.status && draftState.status.is_complete);

        const items = watchlistIds
            .map(id => availMap.get(Number(id)))
            .filter(Boolean);

        if (items.length === 0) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="4" class="text-center" style="padding: 1.4rem; color: var(--apple-muted);">
                        Click <strong>+</strong> next to any available player from your chosen leagues to pin them here.
                    </td>
                </tr>
            `;
            return;
        }

        tbody.innerHTML = items.map((p, idx) => {
            const posFull = !openUserPositions.has(p.pos_code);
            const disabled = isDraftComplete || isSubmittingPick || posFull;
            return `
                <tr>
                    <td class="rank-cell">${idx + 1}</td>
                    <td>
                        <div class="table-main-text">${escapeHtml(p.name)}</div>
                        <div class="table-sub-text">${escapeHtml(p.nationality)} • ${escapeHtml(p.league_name)}</div>
                    </td>
                    <td><span class="pos-badge ${getPosBadgeClass(p.pos_code)}">${escapeHtml(p.pos_code)}</span></td>
                    <td>
                        <button
                            type="button"
                            class="btn-queue-pick ${disabled ? 'is-disabled' : ''}"
                            data-queue-pick-id="${escapeHtml(p.id)}"
                            ${disabled ? 'disabled' : ''}
                        >
                            ${posFull ? 'Full' : 'Call Up'}
                        </button>
                    </td>
                </tr>
            `;
        }).join('');

        tbody.querySelectorAll('[data-queue-pick-id]').forEach(btn => {
            btn.addEventListener('click', () => {
                const pid = Number(btn.getAttribute('data-queue-pick-id'));
                submitDraftPick({ player_id: pid });
            });
        });
    }

    function renderAll() {
        renderStatusTable();
        renderDraftBoard();
        renderAvailablePlayers();
        renderRosterTable();
        renderWatchlist();
    }

    async function submitDraftPick(bodyPayload) {
        if (isSubmittingPick) return;
        isSubmittingPick = true;
        renderAll();

        try {
            const response = await fetch('/api/draft/pick', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken,
                },
                body: JSON.stringify(bodyPayload),
            });
            const data = await response.json();
            if (!response.ok) {
                showBanner(escapeHtml(data.error || 'Could not complete draft pick.'), 'error');
                if (data.draft) {
                    draftState = data.draft;
                }
            } else if (data.draft) {
                draftState = data.draft;
                selectedRoundView = draftState.status.current_round;
                resetTimer();

                const picked = data.picked_player;
                const botPicks = data.bot_picks || [];
                if (picked) {
                    const botSummary = botPicks.length > 0
                        ? ` ${botPicks.length} AI ${botPicks.length === 1 ? 'bot' : 'bots'} then drafted from ${Array.from(new Set(botPicks.map(bp => bp.player && bp.player.league_label).filter(Boolean))).join(', ')}.`
                        : '';
                    showBanner(
                        `<strong>You drafted ${escapeHtml(picked.name)}</strong> (${escapeHtml(picked.pos_code)} • ${escapeHtml(picked.league_label)})!${escapeHtml(botSummary)}`,
                        'info'
                    );
                }
            }
        } catch (err) {
            showBanner('Network error while submitting draft pick. Please try again.', 'error');
        } finally {
            isSubmittingPick = false;
            renderAll();
        }
    }

    async function resetDraft() {
        if (isSubmittingPick) return;
        isSubmittingPick = true;
        renderAll();

        try {
            const response = await fetch('/api/draft/reset', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken,
                },
            });
            const data = await response.json();
            if (response.ok && data.draft) {
                draftState = data.draft;
                selectedRoundView = draftState.status.current_round;
                selectedRosterTeamId = 'user';
                const rosterSelect = document.getElementById('rosterTeamSelect');
                if (rosterSelect) rosterSelect.value = 'user';
                watchlistIds.length = 0;
                localStorage.removeItem(watchlistStorageKey);
                initWatchlist();
                resetTimer();
                showBanner('Draft reset! Opening AI bot picks from your chosen leagues have been simulated and you are on the clock.', 'info');
            }
        } catch (err) {
            showBanner('Unable to reset draft right now.', 'error');
        } finally {
            isSubmittingPick = false;
            renderAll();
        }
    }

    // Event bindings
    document.querySelectorAll('#posFilterGroup .filter-pill').forEach(btn => {
        btn.addEventListener('click', () => {
            selectedPosFilter = btn.getAttribute('data-pos') || 'ALL';
            document.querySelectorAll('#posFilterGroup .filter-pill').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            renderAvailablePlayers();
        });
    });

    document.querySelectorAll('#leagueFilterGroup .league-filter-pill').forEach(btn => {
        btn.addEventListener('click', () => {
            selectedLeagueFilter = btn.getAttribute('data-league-id') || 'ALL';
            document.querySelectorAll('#leagueFilterGroup .league-filter-pill').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            renderAvailablePlayers();
        });
    });

    // Clicking a chosen league badge in the hero banner also filters the Available Players table to that chosen league
    document.querySelectorAll('#chosenLeaguesBannerPills .chosen-league-pill').forEach(pill => {
        pill.addEventListener('click', () => {
            const lid = pill.getAttribute('data-league-id');
            if (!lid) return;
            selectedLeagueFilter = (selectedLeagueFilter === lid) ? 'ALL' : lid;
            document.querySelectorAll('#leagueFilterGroup .league-filter-pill').forEach(b => {
                b.classList.toggle('active', b.getAttribute('data-league-id') === selectedLeagueFilter);
            });
            renderAvailablePlayers();
        });
    });

    const searchInput = document.getElementById('poolSearchInput');
    if (searchInput) {
        searchInput.addEventListener('input', () => {
            searchQuery = searchInput.value || '';
            renderAvailablePlayers();
        });
    }

    document.querySelectorAll('#roundSelectorGroup .round-pill').forEach(btn => {
        btn.addEventListener('click', () => {
            selectedRoundView = Number(btn.getAttribute('data-round')) || 1;
            renderDraftBoard();
        });
    });

    const rosterSelect = document.getElementById('rosterTeamSelect');
    if (rosterSelect) {
        rosterSelect.addEventListener('change', () => {
            selectedRosterTeamId = rosterSelect.value || 'user';
            renderRosterTable();
        });
    }

    const autoBtn = document.getElementById('autoDraftBestBtn');
    if (autoBtn) {
        autoBtn.addEventListener('click', () => {
            submitDraftPick({ auto: true });
        });
    }

    const resetBtn = document.getElementById('resetDraftBtn');
    if (resetBtn) {
        resetBtn.addEventListener('click', () => {
            resetDraft();
        });
    }

    // Initialize
    initWatchlist();
    renderAll();
    startTimer();
})();
