// Controls draft room interaction and bot selections.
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
    let isBotSimulating = false;
    let botSimTimer = null;
    let skipBotSimFn = null;
    let toastHideTimer = null;

    // Watchlist queue (seeded from top available players across chosen leagues)
    const watchlistIds = [];
    const watchlistStorageKey = `callups_watchlist_${(draftState.league && draftState.league.code) || 'default'}`;

    // Handles init watchlist.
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

    // Handles save watchlist.
    function saveWatchlist() {
        try {
            localStorage.setItem(watchlistStorageKey, JSON.stringify(watchlistIds));
        } catch (e) {
            // ignore storage errors
        }
    }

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

    // Handles format millions.
    function formatMillions(amount) {
        const val = Number(amount || 0);
        return `$${(val / 1000000).toFixed(1)}M`;
    }

    // Handles get pos badge class.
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

    // Handles show banner.
    function showBanner(message, type = 'info') {
        const banner = document.getElementById('draftAlertBanner');
        if (!banner) return;
        banner.className = `draft-alert-banner ${type === 'error' ? 'draft-alert-error' : 'draft-alert-info'}`;
        banner.innerHTML = message;
        banner.style.display = 'block';
    }

    // Handles show toast.
    function showToast(htmlContent, variant = 'your-turn', { showSkip = false, autoHideMs = 0 } = {}) {
        const toast = document.getElementById('draftLiveToast');
        if (!toast) return;
        if (toastHideTimer) {
            clearTimeout(toastHideTimer);
            toastHideTimer = null;
        }
        toast.className = `draft-live-toast toast-${variant}`;
        toast.innerHTML = `
            <div>${htmlContent}</div>
            ${showSkip ? '<button type="button" id="toastSkipBotsBtn" class="btn-skip-bots">Skip Bots &rarr;</button>' : ''}
        `;
        toast.style.display = 'flex';
        if (showSkip) {
            const skipBtn = document.getElementById('toastSkipBotsBtn');
            if (skipBtn) {
                skipBtn.addEventListener('click', () => {
                    if (typeof skipBotSimFn === 'function') skipBotSimFn();
                });
            }
        }
        if (autoHideMs > 0) {
            toastHideTimer = setTimeout(() => {
                toast.style.display = 'none';
            }, autoHideMs);
        }
    }

    // Handles clear bot sim timer.
    function clearBotSimTimer() {
        if (botSimTimer) {
            clearInterval(botSimTimer);
            botSimTimer = null;
        }
        skipBotSimFn = null;
        isBotSimulating = false;
    }

    // Handles build stepped draft view.
    function buildSteppedDraftView(finalDraft, prevAvailPlayers, simPickIndex) {
        const baseTeams = (finalDraft.league && finalDraft.league.teams) || [];
        const totalTeams = baseTeams.length || 1;
        const totalRounds = (finalDraft.status && finalDraft.status.total_rounds) || 11;
        const totalPicks = (finalDraft.status && finalDraft.status.total_picks) || (totalTeams * totalRounds);
        // Handles visible picks.
        const visiblePicks = ((finalDraft.all_picks) || []).filter(pk => Number(pk.overall_pick) <= simPickIndex);
        const visiblePickLabels = new Set(visiblePicks.map(pk => String(pk.pick_label)));
        const takenPlayerIds = new Set(
            visiblePicks
                .map(pk => pk.player && pk.player.id !== undefined && pk.player.id !== null ? Number(pk.player.id) : null)
                .filter(v => v !== null)
        );

        // Build stepped rosters and per-team remaining budgets at simPickIndex
        const steppedRosters = {};
        const spentByTeam = {};
        Object.keys(finalDraft.rosters || {}).forEach(tid => {
            let spent = 0;
            steppedRosters[tid] = (finalDraft.rosters[tid] || []).map(slot => {
                if (slot.player && slot.pick_label && !visiblePickLabels.has(String(slot.pick_label))) {
                    return Object.assign({}, slot, {
                        player: null,
                        round: null,
                        pick_label: null,
                        acquired_via: null,
                    });
                }
                if (slot.player) {
                    spent += Number(slot.player.contract_value || 1000000);
                }
                return slot;
            });
            spentByTeam[tid] = spent;
        });

        const steppedTeams = baseTeams.map(tm => {
            const maxB = Number(tm.max_budget || finalDraft.league.team_budget || 100000000);
            const spentB = spentByTeam[String(tm.id)] || 0;
            const remB = Math.max(0, maxB - spentB);
            return Object.assign({}, tm, {
                spent_budget: spentB,
                remaining_budget: remB,
                spent_budget_label: formatMillions(spentB),
                remaining_budget_label: formatMillions(remB),
            });
        });

        const simRound = Math.min(totalRounds, Math.floor(simPickIndex / totalTeams) + 1);
        const simPickInRound = (simPickIndex % totalTeams) + 1;
        const onClockTeam = (simRound % 2 === 1)
            ? steppedTeams[simPickInRound - 1]
            : steppedTeams[totalTeams - simPickInRound];

        let upNextTeam = null;
        let nextPickLabel = 'Done';
        if (simPickIndex + 1 < totalPicks) {
            const nRound = Math.floor((simPickIndex + 1) / totalTeams) + 1;
            const nPick = ((simPickIndex + 1) % totalTeams) + 1;
            upNextTeam = (nRound % 2 === 1)
                ? steppedTeams[nPick - 1]
                : steppedTeams[totalTeams - nPick];
            nextPickLabel = `${nRound}.${String(nPick).padStart(2, '0')}`;
        }

        const userTeam = steppedTeams.find(t => t.is_user) || steppedTeams[0];
        const userMaxB = Number((userTeam && userTeam.max_budget) || 100000000);
        const userSpentB = spentByTeam.user || 0;
        const userRemB = Math.max(0, userMaxB - userSpentB);
        const openUserPos = Array.from(new Set(
            (steppedRosters.user || []).filter(s => !s.player).map(s => s.pos_code)
        ));

        const poolSource = (Array.isArray(prevAvailPlayers) && prevAvailPlayers.length > 0)
            ? prevAvailPlayers
            : (finalDraft.available_players || []);
        const steppedAvail = poolSource.filter(p => !takenPlayerIds.has(Number(p.id)));
        const openUserPosSet = new Set(openUserPos);
        const minContractFallback = Number(finalDraft.league.min_contract_value || 1000000);
        const steppedCanAfford = openUserPosSet.size > 0
            ? steppedAvail.some(p => openUserPosSet.has(p.pos_code) && Number(p.contract_value || minContractFallback) <= userRemB)
            : (userRemB >= minContractFallback);

        return {
            league: Object.assign({}, finalDraft.league, {
                teams: steppedTeams,
            }),
            status: Object.assign({}, finalDraft.status, {
                is_complete: simPickIndex >= totalPicks,
                current_pick_index: simPickIndex,
                overall_pick: Math.min(simPickIndex + 1, totalPicks),
                total_picks: totalPicks,
                current_round: simRound,
                pick_in_round: simPickInRound,
                pick_label: `${simRound}.${String(simPickInRound).padStart(2, '0')}`,
                on_the_clock: onClockTeam,
                up_next: upNextTeam,
                next_pick_label: nextPickLabel,
                open_user_positions: openUserPos,
                user_budget: {
                    max_budget: userMaxB,
                    spent_budget: userSpentB,
                    remaining_budget: userRemB,
                    max_budget_label: formatMillions(userMaxB),
                    spent_budget_label: formatMillions(userSpentB),
                    remaining_budget_label: formatMillions(userRemB),
                    can_afford_pick: steppedCanAfford,
                },
            }),
            all_picks: visiblePicks,
            rosters: steppedRosters,
            available_players: steppedAvail,
        };
    }

    // Handles get board rows for round.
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
                if (completedPick.passed) {
                    rowStatus = 'passed';
                    statusText = completedPick.pass_reason || 'Passed';
                } else {
                    rowStatus = 'completed';
                    statusText = 'Locked In';
                }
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

    // Handles render status table.
    function renderStatusTable() {
        const st = draftState.status;
        const badgeCell = document.getElementById('statusTurnBadgeCell');
        const roundPickEl = document.getElementById('statusRoundPickText');
        const overallPickEl = document.getElementById('statusOverallPickText');
        const avatarEl = document.getElementById('statusOnClockAvatar');
        const nameEl = document.getElementById('statusOnClockName');
        const managerEl = document.getElementById('statusOnClockManager');
        const budgetRemEl = document.getElementById('statusUserBudgetRemaining');
        const budgetSubEl = document.getElementById('statusUserBudgetSub');
        const upNextNameEl = document.getElementById('statusUpNextName');
        const upNextSubEl = document.getElementById('statusUpNextSub');
        const autoBtn = document.getElementById('autoDraftBestBtn');
        const passPickBtn = document.getElementById('passPickBtn');
        const postDraftLink = document.getElementById('postDraftRecruitLink');
        const userBudget = st.user_budget || {};
        const canAffordPick = userBudget.can_afford_pick !== false;
        const isUserTurnNow = Boolean(!st.is_complete && !isBotSimulating && st.on_the_clock && st.on_the_clock.is_user);

        if (badgeCell) {
            if (st.is_complete) {
                badgeCell.innerHTML = '<span class="card-tag tag-blue">Draft Complete</span>';
            } else if (isSubmittingPick) {
                badgeCell.innerHTML = '<span class="card-tag tag-purple">Submitting Pick...</span>';
            } else if (isUserTurnNow) {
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
                if (st.on_the_clock.is_user) {
                    avatarEl.textContent = 'YOU';
                    avatarEl.className = 'manager-avatar you-avatar';
                    avatarEl.style.display = 'inline-flex';
                } else {
                    avatarEl.textContent = '';
                    avatarEl.style.display = 'none';
                }
            }
            if (nameEl) nameEl.textContent = st.on_the_clock.name;
            if (managerEl) {
                managerEl.textContent = `${st.on_the_clock.manager}${st.on_the_clock.is_user ? ' (You)' : ''}`;
            }
        }
        if (budgetRemEl && userBudget.remaining_budget_label) {
            budgetRemEl.textContent = userBudget.remaining_budget_label;
            budgetRemEl.classList.toggle('budget-depleted', !canAffordPick);
        }
        if (budgetSubEl && userBudget.max_budget_label) {
            budgetSubEl.textContent = `of ${userBudget.max_budget_label} Max`;
        }
        if (st.up_next && !st.is_complete) {
            if (upNextNameEl) upNextNameEl.textContent = `${st.up_next.manager} — ${st.up_next.name}`;
            if (upNextSubEl) upNextSubEl.textContent = `Pick ${st.next_pick_label} (Snake)`;
        } else {
            if (upNextNameEl) upNextNameEl.textContent = st.is_complete ? 'All Squads Locked' : 'Final Pick';
            if (upNextSubEl) upNextSubEl.textContent = 'End of Draft';
        }
        if (autoBtn) {
            autoBtn.disabled = Boolean(!isUserTurnNow || isSubmittingPick || !canAffordPick);
        }
        if (passPickBtn) {
            passPickBtn.disabled = Boolean(!isUserTurnNow || isSubmittingPick);
        }
        if (postDraftLink) {
            postDraftLink.style.display = st.is_complete ? 'inline-flex' : 'none';
        }
    }

    // Handles render draft board.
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
            const rowClass = (row.row_status === 'completed' || row.row_status === 'passed')
                ? 'row-completed'
                : (row.row_status === 'active' ? 'row-active-clock' : '');
            const avatarMarkup = (row.team && row.team.is_user)
                ? '<span class="manager-avatar you-avatar">YOU</span>'
                : '';
            const teamRemBudget = (row.team && row.team.remaining_budget_label) ? ` • ${row.team.remaining_budget_label} left` : '';

            let playerCells = '';
            if (row.pick && row.pick.player) {
                const pl = row.pick.player;
                playerCells = `
                    <td class="player-picked-cell">
                        <div>${escapeHtml(pl.name)} <span class="contract-inline-badge">${escapeHtml(pl.contract_label || '$1.0M')}</span></div>
                        <div class="table-sub-text">${escapeHtml(pl.role || pl.position)}</div>
                    </td>
                    <td><span class="status-pill status-locked">Locked In</span></td>
                `;
            } else if (row.row_status === 'passed') {
                playerCells = `
                    <td class="table-sub-text" style="font-style: italic;">Pick Passed (${escapeHtml(row.status_text)})</td>
                    <td><span class="status-pill status-queued">${escapeHtml(row.status_text)}</span></td>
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
                            ${avatarMarkup}
                            <div>
                                <div class="table-main-text">${escapeHtml(row.team.name)}</div>
                                <div class="table-sub-text">${escapeHtml(row.team.manager)}${escapeHtml(teamRemBudget)}</div>
                            </div>
                        </div>
                    </td>
                    ${playerCells}
                </tr>
            `;
        }).join('');
    }

    // Handles render available players.
    function renderAvailablePlayers() {
        const tbody = document.getElementById('availablePlayersTableBody');
        const countEl = document.getElementById('availableCountText');
        if (!tbody) return;

        const avail = draftState.available_players || [];
        const openUserPositions = new Set((draftState.status && draftState.status.open_user_positions) || []);
        const isDraftComplete = Boolean(draftState.status && draftState.status.is_complete);
        const userBudget = (draftState.status && draftState.status.user_budget) || {};
        const remBudget = Number(userBudget.remaining_budget != null ? userBudget.remaining_budget : 0);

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
                    <td colspan="9" class="text-center" style="padding: 2rem; color: var(--apple-muted);">
                        No available players match the active filters. Try selecting "All Chosen Leagues" or another position filter.
                    </td>
                </tr>
            `;
            return;
        }

        const isUserTurnNow = Boolean(
            !isDraftComplete
            && !isBotSimulating
            && draftState.status
            && draftState.status.on_the_clock
            && draftState.status.on_the_clock.is_user
        );

        tbody.innerHTML = filtered.map(p => {
            const posFull = !openUserPositions.has(p.pos_code);
            const playerCost = Number(p.contract_value || 1000000);
            const overBudget = playerCost > remBudget;
            const isPinned = watchlistIds.includes(Number(p.id));
            const disableDraft = !isUserTurnNow || isSubmittingPick || posFull || overBudget;
            let draftLabel = 'Draft';
            if (isDraftComplete) {
                draftLabel = 'Done';
            } else if (isSubmittingPick) {
                draftLabel = 'Drafting...';
            } else if (!isUserTurnNow) {
                draftLabel = 'Bot Picking...';
            } else if (posFull) {
                draftLabel = `${p.pos_code} Full`;
            } else if (overBudget) {
                draftLabel = 'Over Budget';
            }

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
                    <td class="contract-cell">${escapeHtml(p.contract_label || '$1.0M')}</td>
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

    // Handles render roster table.
    function renderRosterTable() {
        const tbody = document.getElementById('rosterSlotsTableBody');
        const ownerTag = document.getElementById('rosterOwnerTag');
        const budgetTag = document.getElementById('rosterBudgetTag');
        const headingTitle = document.getElementById('rosterHeadingTitle');
        const filledSubtitle = document.getElementById('rosterFilledSubtitle');
        const rosterSelectEl = document.getElementById('rosterTeamSelect');
        if (!tbody) return;

        const teams = (draftState.league && draftState.league.teams) || [];
        if (rosterSelectEl && teams.length > 0) {
            Array.from(rosterSelectEl.options).forEach(opt => {
                const tmObj = teams.find(t => String(t.id) === String(opt.value));
                if (tmObj) {
                    const budgetSuffix = `(${tmObj.remaining_budget_label || '$100.0M'} / ${tmObj.max_budget_label || '$100.0M'})`;
                    opt.textContent = tmObj.is_user
                        ? `YOU — ${tmObj.name} ${budgetSuffix}`
                        : `${tmObj.name} ${budgetSuffix}`;
                }
            });
        }

        const activeTeam = teams.find(t => String(t.id) === String(selectedRosterTeamId)) || teams[0];
        const slots = (draftState.rosters && draftState.rosters[selectedRosterTeamId]) || [];
        const filledCount = slots.filter(s => s.player !== null).length;

        if (activeTeam) {
            if (ownerTag) {
                ownerTag.textContent = activeTeam.is_user ? 'Your Squad' : `${activeTeam.manager} Squad`;
                ownerTag.className = `card-tag ${activeTeam.is_user ? 'tag-blue' : 'tag-purple'}`;
                ownerTag.style.marginBottom = '0';
            }
            if (budgetTag) {
                budgetTag.textContent = `${activeTeam.remaining_budget_label || '$100.0M'} / ${activeTeam.max_budget_label || '$100.0M'}`;
                budgetTag.style.marginBottom = '0';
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
                            <div class="table-sub-text">${escapeHtml(pl.league_label)} • ${escapeHtml(pl.contract_label || '$1.0M')}</div>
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

    // Handles render watchlist.
    function renderWatchlist() {
        const tbody = document.getElementById('watchlistQueueTableBody');
        if (!tbody) return;

        const availMap = new Map(((draftState.available_players) || []).map(p => [Number(p.id), p]));
        const openUserPositions = new Set((draftState.status && draftState.status.open_user_positions) || []);
        const isDraftComplete = Boolean(draftState.status && draftState.status.is_complete);
        const userBudget = (draftState.status && draftState.status.user_budget) || {};
        const remBudget = Number(userBudget.remaining_budget != null ? userBudget.remaining_budget : 0);
        const isUserTurnNow = Boolean(
            !isDraftComplete
            && !isBotSimulating
            && draftState.status
            && draftState.status.on_the_clock
            && draftState.status.on_the_clock.is_user
        );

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
            const playerCost = Number(p.contract_value || 1000000);
            const overBudget = playerCost > remBudget;
            const disabled = !isUserTurnNow || isSubmittingPick || posFull || overBudget;
            let btnLabel = 'Call Up';
            if (isDraftComplete) {
                btnLabel = 'Done';
            } else if (!isUserTurnNow || isSubmittingPick) {
                btnLabel = 'Wait...';
            } else if (posFull) {
                btnLabel = 'Full';
            } else if (overBudget) {
                btnLabel = 'Over Cap';
            }
            return `
                <tr>
                    <td class="rank-cell">${idx + 1}</td>
                    <td>
                        <div class="table-main-text">${escapeHtml(p.name)}</div>
                        <div class="table-sub-text">${escapeHtml(p.nationality)} • ${escapeHtml(p.league_name)} • ${escapeHtml(p.contract_label || '$1.0M')}</div>
                    </td>
                    <td><span class="pos-badge ${getPosBadgeClass(p.pos_code)}">${escapeHtml(p.pos_code)}</span></td>
                    <td>
                        <button
                            type="button"
                            class="btn-queue-pick ${disabled ? 'is-disabled' : ''}"
                            data-queue-pick-id="${escapeHtml(p.id)}"
                            ${disabled ? 'disabled' : ''}
                        >
                            ${escapeHtml(btnLabel)}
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

    // Handles render all.
    function renderAll() {
        renderStatusTable();
        renderDraftBoard();
        renderAvailablePlayers();
        renderRosterTable();
        renderWatchlist();
    }

    // Handles submit draft pick.
    async function submitDraftPick(bodyPayload) {
        if (isSubmittingPick || isBotSimulating) return;
        const prevPickIndex = (draftState.status && typeof draftState.status.current_pick_index === 'number')
            ? draftState.status.current_pick_index
            : 0;
        const prevAvailPlayers = (draftState.available_players || []).slice();

        isSubmittingPick = true;
        renderAll();

        let startedSteppedBots = false;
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
                const errMsg = escapeHtml(data.error || 'Could not complete draft pick.');
                showBanner(errMsg, 'error');
                showToast(`<strong>Pick Unavailable:</strong> ${errMsg}`, 'error', { autoHideMs: 5000 });
                if (data.draft) {
                    draftState = data.draft;
                }
            } else if (data.draft) {
                const finalDraft = data.draft;
                const finalPickIndex = (finalDraft.status && typeof finalDraft.status.current_pick_index === 'number')
                    ? finalDraft.status.current_pick_index
                    : prevPickIndex;
                const picked = data.picked_player;
                const botPicks = data.bot_picks || [];
                const remLabel = (finalDraft.status.user_budget && finalDraft.status.user_budget.remaining_budget_label) || '';
                const completeSuffix = finalDraft.status.is_complete
                    ? ' <strong>Draft complete!</strong> You can now recruit players into any open Starting XI slots with remaining budget in the <a href="/players" style="text-decoration: underline; font-weight: 700;">Players tab</a>.'
                    : '';

                // Handles finish to final state.
                const finishToFinalState = () => {
                    clearBotSimTimer();
                    draftState = finalDraft;
                    selectedRoundView = finalDraft.status.current_round;
                    renderAll();

                    if (picked) {
                        const botSummary = botPicks.length > 0
                            ? ` ${botPicks.length} AI ${botPicks.length === 1 ? 'bot' : 'bots'} then drafted from ${Array.from(new Set(botPicks.map(bp => bp.player && bp.player.league_label).filter(Boolean))).join(', ')}.`
                            : '';
                        showBanner(
                            `<strong>You drafted ${escapeHtml(picked.name)}</strong> (${escapeHtml(picked.pos_code)} • ${escapeHtml(picked.contract_label || '$1.0M')} • ${escapeHtml(remLabel)} budget left)!${escapeHtml(botSummary)}${completeSuffix}`,
                            'info'
                        );
                    } else if (data.passed_pick) {
                        showBanner(
                            `<strong>Pick passed.</strong> Available budget remains <strong>${escapeHtml(remLabel)}</strong>.${completeSuffix}`,
                            'info'
                        );
                    }

                    if (finalDraft.status.is_complete) {
                        showToast(
                            '<strong>Draft Complete!</strong> All rounds finished.',
                            'your-turn',
                            { autoHideMs: 5000 }
                        );
                    } else {
                        showToast(
                            `<strong>Your Turn!</strong> Round ${escapeHtml(finalDraft.status.current_round)} &bull; Pick ${escapeHtml(finalDraft.status.pick_in_round)} — You are back on the clock.`,
                            'your-turn',
                            { autoHideMs: 4200 }
                        );
                    }
                };

                if (finalPickIndex > prevPickIndex + 1) {
                    startedSteppedBots = true;
                    isSubmittingPick = false;
                    isBotSimulating = true;
                    let simIdx = prevPickIndex + 1;
                    skipBotSimFn = finishToFinalState;

                    const picksByOverall = new Map(((finalDraft.all_picks) || []).map(pk => [Number(pk.overall_pick), pk]));

                    // Handles apply sim step.
                    const applySimStep = () => {
                        draftState = buildSteppedDraftView(finalDraft, prevAvailPlayers, simIdx);
                        selectedRoundView = draftState.status.current_round;
                        renderAll();

                        const onClock = draftState.status.on_the_clock;
                        const justCompleted = picksByOverall.get(simIdx);
                        const onClockLabel = onClock ? `${escapeHtml(onClock.name)} (${escapeHtml(draftState.status.pick_label)})` : 'Next Club';

                        if (simIdx === prevPickIndex + 1) {
                            const userActionHtml = picked
                                ? `<strong>You drafted ${escapeHtml(picked.name)}!</strong>`
                                : '<strong>Pick passed!</strong>';
                            showBanner(`${userActionHtml} AI clubs are now making their picks — <strong>${onClockLabel}</strong> is on the clock...`, 'info');
                            showToast(
                                `${userActionHtml}<br><span style="color:#d98ff8;">Bot Picking:</span> ${onClockLabel} on the clock...`,
                                'bot',
                                { showSkip: true }
                            );
                        } else if (justCompleted) {
                            const botAction = justCompleted.player
                                ? `drafted <strong>${escapeHtml(justCompleted.player.name)}</strong> (${escapeHtml(justCompleted.player.pos_code)})`
                                : `passed (${escapeHtml(justCompleted.pass_reason || 'Passed')})`;
                            showBanner(
                                `<strong>${escapeHtml(justCompleted.team_name)}</strong> (${escapeHtml(justCompleted.pick_label)}) ${botAction}. Next: <strong>${onClockLabel}</strong>...`,
                                'info'
                            );
                            showToast(
                                `<strong>${escapeHtml(justCompleted.team_name)}</strong> ${botAction}<br><span style="color:#d98ff8;">On The Clock:</span> ${onClockLabel}`,
                                'bot',
                                { showSkip: true }
                            );
                        }
                    };

                    applySimStep();
                    botSimTimer = setInterval(() => {
                        simIdx += 1;
                        if (simIdx >= finalPickIndex) {
                            finishToFinalState();
                        } else {
                            applySimStep();
                        }
                    }, 520);
                } else {
                    isSubmittingPick = false;
                    finishToFinalState();
                }
            }
        } catch (err) {
            showBanner('Network error while submitting draft pick. Please try again.', 'error');
            showToast('<strong>Network error</strong> while submitting draft pick.', 'error', { autoHideMs: 5000 });
        } finally {
            isSubmittingPick = false;
            if (!startedSteppedBots) {
                renderAll();
            }
        }
    }

    // Handles reset draft.
    async function resetDraft() {
        if (isSubmittingPick) return;
        clearBotSimTimer();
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
                showBanner('Draft reset! Opening AI bot picks from your chosen leagues have been simulated and you are on the clock.', 'info');
                showToast('<strong>Draft Reset!</strong> Round 1 — Your Turn.', 'your-turn', { autoHideMs: 3500 });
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

    const passPickBtn = document.getElementById('passPickBtn');
    if (passPickBtn) {
        passPickBtn.addEventListener('click', () => {
            submitDraftPick({ pass_pick: true });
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
})();
