// Controls player trade selection and submission.
(function () {
    const dataScript = document.getElementById('tradeTeamsPayload');
    if (!dataScript) return;

    let tradeTeams = [];
    try {
        tradeTeams = JSON.parse(dataScript.textContent || '[]');
    } catch (err) {
        console.error('Failed to parse trade teams payload:', err);
        return;
    }

    const teamsById = new Map();
    let userTeam = null;

    // Handles hydrate teams.
    function hydrateTeams(nextTeams) {
        if (!Array.isArray(nextTeams)) return;
        tradeTeams = nextTeams;
        teamsById.clear();
        userTeam = null;
        tradeTeams.forEach((tm) => {
            teamsById.set(String(tm.id), tm);
            if (tm.is_user) userTeam = tm;
        });
    }

    hydrateTeams(tradeTeams);

    const platformCard = document.getElementById('tradePlatformCard');
    const teamSelect = document.getElementById('tradeTeamSelect');
    const leftTileList = document.getElementById('leftTradeTileList');
    const rightTileList = document.getElementById('rightTradeTileList');
    const leftBudgetMeter = document.getElementById('leftBudgetMeter');
    const rightBudgetMeter = document.getElementById('rightBudgetMeter');
    const finalizeTradeBtn = document.getElementById('finalizeTradeBtn');
    const finalizeStatus = document.getElementById('tradeFinalizeStatus');

    const modalBackdrop = document.getElementById('tradePlayerModal');
    const modalTeamTag = document.getElementById('tradeModalTeamTag');
    const modalTitle = document.getElementById('tradeModalTitle');
    const modalCloseBtn = document.getElementById('tradeModalCloseBtn');
    const modalSearchInput = document.getElementById('tradeModalSearch');
    const modalPosFilters = document.querySelectorAll('#tradeModalPosFilters .filter-pill');
    const modalPlayerList = document.getElementById('tradeModalPlayerList');

    let selectedPartnerTeamId = '';
    let selectedLeftPlayers = [];
    let selectedRightPlayers = [];
    let isFinalizing = false;

    let activeModalSide = null; // 'left' | 'right'
    let activeSlotIndex = null; // number when swapping a filled tile, or null when filling the open slot
    let activePosFilter = 'ALL';

    // Handles esc html.
    function escHtml(val) {
        return String(val ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    // Handles get pos theme.
    function getPosTheme(posCode) {
        switch (String(posCode || '').toUpperCase()) {
            case 'ATT':
                return 'pos-attacker';
            case 'MID':
                return 'pos-midfielder';
            case 'DEF':
                return 'pos-defender';
            case 'GK':
                return 'pos-goalkeeper';
            default:
                return 'pos-midfielder';
        }
    }

    // Handles get initials.
    function getInitials(name) {
        const parts = String(name || 'P').trim().split(/\s+/).filter(Boolean);
        if (parts.length === 0) return 'P';
        if (parts.length === 1) return parts[0][0].toUpperCase();
        return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }

    // Handles format dollars.
    function formatDollars(amount) {
        const value = Number(amount || 0);
        const absolute = Math.abs(value);
        return `$${(absolute / 1_000_000).toFixed(1)}M`;
    }

    // Handles sum contract values.
    function sumContractValues(players) {
        return (Array.isArray(players) ? players : []).reduce(
            (total, player) => total + Math.max(0, Number(player.contract_value || 0)),
            0
        );
    }

    // Handles get budget result.
    function getBudgetResult(teamObj, outgoingPlayers, incomingPlayers) {
        if (!teamObj) return null;
        const maxBudget = Math.max(0, Number(teamObj.max_budget || 0));
        const spentBudget = Math.max(0, Number(teamObj.spent_budget || 0));
        const resultingSpent = Math.max(
            0,
            spentBudget
                - sumContractValues(outgoingPlayers)
                + sumContractValues(incomingPlayers)
        );
        return {
            maxBudget,
            resultingSpent,
            isOverBudget: maxBudget > 0 && resultingSpent > maxBudget,
        };
    }

    // Handles render budget meter.
    function renderBudgetMeter(meterEl, teamObj, outgoingPlayers, incomingPlayers, hasTradeChange) {
        if (!meterEl || !teamObj) return;

        const maxBudget = Math.max(0, Number(teamObj.max_budget || 0));
        const spentBudget = Math.max(0, Number(teamObj.spent_budget || 0));
        const outgoingValue = sumContractValues(outgoingPlayers);
        const incomingValue = sumContractValues(incomingPlayers);
        const resultingSpent = maxBudget > 0
            ? Math.max(0, spentBudget - outgoingValue + incomingValue)
            : 0;
        const resultingRemaining = Math.max(0, maxBudget - resultingSpent);
        const budgetDelta = outgoingValue - incomingValue;
        const occupiedPercent = maxBudget > 0
            ? Math.max(0, Math.min(100, (resultingSpent / maxBudget) * 100))
            : 0;

        const usedEl = meterEl.querySelector('.trade-budget-used');
        const remainingEl = meterEl.querySelector('.trade-budget-remaining');
        const deltaEl = meterEl.querySelector('.trade-budget-delta');
        const trackEl = meterEl.querySelector('.trade-budget-track');
        const fillEl = meterEl.querySelector('.trade-budget-fill');

        if (usedEl) usedEl.textContent = `${formatDollars(resultingSpent)} used`;
        if (remainingEl) remainingEl.textContent = `${formatDollars(resultingRemaining)} remaining`;
        if (fillEl) fillEl.style.width = `${occupiedPercent}%`;
        if (trackEl) trackEl.setAttribute('aria-valuenow', occupiedPercent.toFixed(1));

        if (deltaEl) {
            deltaEl.classList.remove('is-positive', 'is-negative');
            if (!hasTradeChange) {
                deltaEl.textContent = 'No trade change';
            } else if (budgetDelta > 0) {
                deltaEl.classList.add('is-positive');
                deltaEl.textContent = `+${formatDollars(budgetDelta)} available`;
            } else if (budgetDelta < 0) {
                deltaEl.classList.add('is-negative');
                deltaEl.textContent = `-${formatDollars(budgetDelta)} available`;
            } else {
                deltaEl.textContent = '$0.0M change';
            }
        }
    }

    // Handles build open slot html.
    function buildOpenSlotHtml(side, isClickable, teamObj, filledCount) {
        const teamName = teamObj ? teamObj.name : (side === 'left' ? 'Your Team' : 'Selected Team');
        const totalSigned = teamObj ? Number(teamObj.player_count || 0) : 0;
        const remainingCount = Math.max(0, totalSigned - filledCount);

        let mainText;
        let subText;
        if (!isClickable) {
            mainText = side === 'left' ? 'Select a team first' : 'Select a team above';
            subText = 'Choose a trade partner to unlock tiles';
        } else if (filledCount > 0) {
            mainText = `+ Add Another ${teamName} Player`;
            subText = remainingCount > 0
                ? `${remainingCount} more signed ${remainingCount === 1 ? 'player' : 'players'} available`
                : 'All signed players added to trade';
        } else {
            mainText = `Select ${teamName} Player`;
            subText = `Click to choose from ${totalSigned} signed ${totalSigned === 1 ? 'player' : 'players'}`;
        }

        const interactiveAttrs = isClickable
            ? 'role="button" tabindex="0" aria-disabled="false"'
            : 'aria-disabled="true"';

        return `
            <li
                class="squad-player-tile squad-open-slot${isClickable ? ' is-clickable' : ''}"
                data-side="${escHtml(side)}"
                data-open-slot="1"
                ${interactiveAttrs}
            >
                <div class="squad-open-avatar">+</div>
                <span class="squad-open-text">${escHtml(mainText)}</span>
                <span class="trade-slot-subtext">${escHtml(subText)}</span>
            </li>
        `;
    }

    // Handles build filled player html.
    function buildFilledPlayerHtml(side, slotIndex, player, teamObj) {
        const theme = getPosTheme(player.pos_code);
        const initials = getInitials(player.name);
        const metaLine = [player.nationality, player.league_label].filter(Boolean).join(' • ');

        return `
            <li
                class="squad-player-tile is-clickable has-selected-player"
                data-side="${escHtml(side)}"
                data-slot-index="${slotIndex}"
                role="button"
                tabindex="0"
                aria-disabled="false"
            >
                <div>
                    <div class="squad-tile-top">
                        <div class="player-avatar-wrap squad-avatar ${theme}">
                            ${player.photo ? `
                                <img
                                    src="${escHtml(player.photo)}"
                                    alt="${escHtml(player.name)}"
                                    class="player-avatar-img"
                                    loading="lazy"
                                    onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';"
                                >
                                <div class="player-avatar-initials" style="display: none;">${escHtml(initials)}</div>
                            ` : `
                                <div class="player-avatar-initials">${escHtml(initials)}</div>
                            `}
                        </div>
                        <div class="trade-tile-actions">
                            <span class="pos-badge ${theme}">
                                <span class="pos-dot"></span>
                                ${escHtml(player.pos_code || 'MID')}
                            </span>
                            <button
                                type="button"
                                class="trade-clear-btn"
                                data-clear-side="${escHtml(side)}"
                                data-clear-index="${slotIndex}"
                                aria-label="Remove ${escHtml(player.name)} from trade"
                                title="Remove player from slot"
                            >&times;</button>
                        </div>
                    </div>

                    <div class="squad-player-info" style="margin-top: 0.85rem;">
                        <span class="squad-player-name" title="${escHtml(player.name)}">${escHtml(player.name)}</span>
                        <span class="squad-player-meta" title="${escHtml(player.role || player.position)}">${escHtml(player.role || player.position)}</span>
                        <span class="squad-player-meta">${escHtml(metaLine || (teamObj ? teamObj.name : ''))}</span>
                    </div>
                </div>

                <div class="trade-tile-metrics">
                    <span class="trade-contract-pill">${escHtml(player.contract_label || '$1.0M')}</span>
                    <span class="trade-pts-pill">${Number(player.proj_pts || 0).toFixed(1)} Proj Pts</span>
                    <span class="trade-swap-hint">Click tile to swap player</span>
                </div>
            </li>
        `;
    }

    // Handles render side list.
    function renderSideList(listEl, side, selectedPlayers, isReady, teamObj) {
        if (!listEl) return;
        if (!isReady) {
            listEl.innerHTML = buildOpenSlotHtml(side, false, teamObj, 0);
            return;
        }

        const filledTilesHtml = selectedPlayers
            .map((pl, idx) => buildFilledPlayerHtml(side, idx, pl, teamObj))
            .join('');
        const openSlotHtml = buildOpenSlotHtml(side, true, teamObj, selectedPlayers.length);

        listEl.innerHTML = filledTilesHtml + openSlotHtml;
    }

    // Handles sync tiles ui.
    function syncTilesUI() {
        const partnerTeam = selectedPartnerTeamId ? teamsById.get(selectedPartnerTeamId) : null;
        const isReady = Boolean(partnerTeam);

        if (platformCard) {
            platformCard.classList.toggle('is-ready', isReady);
        }

        renderSideList(leftTileList, 'left', selectedLeftPlayers, isReady, userTeam);
        renderSideList(rightTileList, 'right', selectedRightPlayers, isReady, partnerTeam);

        if (userTeam) {
            renderBudgetMeter(
                leftBudgetMeter,
                userTeam,
                selectedLeftPlayers,
                selectedRightPlayers,
                isReady && (selectedLeftPlayers.length > 0 || selectedRightPlayers.length > 0)
            );
        }

        if (partnerTeam) {
            renderBudgetMeter(
                rightBudgetMeter,
                partnerTeam,
                selectedRightPlayers,
                selectedLeftPlayers,
                selectedLeftPlayers.length > 0 || selectedRightPlayers.length > 0
            );
        } else if (rightBudgetMeter) {
            const usedEl = rightBudgetMeter.querySelector('.trade-budget-used');
            const remainingEl = rightBudgetMeter.querySelector('.trade-budget-remaining');
            const deltaEl = rightBudgetMeter.querySelector('.trade-budget-delta');
            const trackEl = rightBudgetMeter.querySelector('.trade-budget-track');
            const fillEl = rightBudgetMeter.querySelector('.trade-budget-fill');
            if (usedEl) usedEl.textContent = '$0.0M used';
            if (remainingEl) remainingEl.textContent = '$0.0M remaining';
            if (deltaEl) {
                deltaEl.classList.remove('is-positive', 'is-negative');
                deltaEl.textContent = 'Select a team';
            }
            if (fillEl) fillEl.style.width = '0%';
            if (trackEl) trackEl.setAttribute('aria-valuenow', '0');
        }

        const hasSelection = Boolean(
            partnerTeam
            && selectedLeftPlayers.length > 0
            && selectedRightPlayers.length > 0
        );
        const leftResult = hasSelection ? getBudgetResult(userTeam, selectedLeftPlayers, selectedRightPlayers) : null;
        const rightResult = hasSelection ? getBudgetResult(partnerTeam, selectedRightPlayers, selectedLeftPlayers) : null;
        const isOverBudget = Boolean(
            (leftResult && leftResult.isOverBudget)
            || (rightResult && rightResult.isOverBudget)
        );

        if (finalizeTradeBtn) {
            finalizeTradeBtn.disabled = isFinalizing || !hasSelection || isOverBudget;
        }

        if (finalizeStatus && !isFinalizing) {
            finalizeStatus.classList.remove('is-error', 'is-success');
            if (!partnerTeam) {
                finalizeStatus.textContent = '';
            } else if (selectedLeftPlayers.length === 0 || selectedRightPlayers.length === 0) {
                finalizeStatus.textContent = 'Select at least one player from each team.';
            } else if (isOverBudget) {
                finalizeStatus.textContent = 'Trade rejected: one team would go over budget.';
                finalizeStatus.classList.add('is-error');
            } else {
                finalizeStatus.textContent = 'Trade is within both teams’ budgets.';
            }
        }
    }

    // Handles render modal players.
    function renderModalPlayers() {
        if (!modalPlayerList || !activeModalSide) return;
        const targetTeam = activeModalSide === 'left' ? userTeam : teamsById.get(selectedPartnerTeamId);
        if (!targetTeam) return;

        const sideList = activeModalSide === 'left' ? selectedLeftPlayers : selectedRightPlayers;
        const currentSlotPlayer = (activeSlotIndex !== null && sideList[activeSlotIndex]) ? sideList[activeSlotIndex] : null;
        const alreadyPickedIds = new Set(
            sideList
                .filter((_, idx) => idx !== activeSlotIndex)
                .map((p) => String(p.id))
        );

        const query = (modalSearchInput ? modalSearchInput.value : '').trim().toLowerCase();
        const allPlayers = Array.isArray(targetTeam.players) ? targetTeam.players : [];

        if (allPlayers.length === 0) {
            modalPlayerList.innerHTML = `
                <li class="trade-modal-empty">
                    No signed players on <strong>${escHtml(targetTeam.name)}</strong> yet. Complete picks in the Draft Room first.
                </li>
            `;
            return;
        }

        const filtered = allPlayers.filter((pl) => {
            if (activePosFilter !== 'ALL' && String(pl.pos_code || '').toUpperCase() !== activePosFilter) {
                return false;
            }
            if (!query) return true;
            const hay = `${pl.name || ''} ${pl.role || ''} ${pl.league_label || ''} ${pl.nationality || ''}`.toLowerCase();
            return hay.includes(query);
        });

        if (filtered.length === 0) {
            modalPlayerList.innerHTML = `
                <li class="trade-modal-empty">
                    No players match your current filter on <strong>${escHtml(targetTeam.name)}</strong>.
                </li>
            `;
            return;
        }

        modalPlayerList.innerHTML = filtered.map((pl) => {
            const theme = getPosTheme(pl.pos_code);
            const initials = getInitials(pl.name);
            const pidStr = String(pl.id);
            const isCurrentSlotPick = Boolean(currentSlotPlayer && String(currentSlotPlayer.id) === pidStr);
            const isAlreadyInOtherSlot = alreadyPickedIds.has(pidStr);
            const subInfo = [pl.slot, pl.role || pl.position, pl.league_label].filter(Boolean).join(' • ');

            return `
                <li>
                    <button
                        type="button"
                        class="trade-modal-player-btn${isCurrentSlotPick ? ' is-current-pick' : ''}${isAlreadyInOtherSlot ? ' is-already-added' : ''}"
                        data-pick-player-id="${escHtml(pl.id)}"
                        ${isAlreadyInOtherSlot ? 'disabled' : ''}
                    >
                        <div class="trade-modal-player-left">
                            <div class="player-avatar-wrap ${theme}">
                                ${pl.photo ? `
                                    <img
                                        src="${escHtml(pl.photo)}"
                                        alt="${escHtml(pl.name)}"
                                        class="player-avatar-img"
                                        loading="lazy"
                                        onerror="this.style.display='none'; this.nextElementSibling.style.display='flex';"
                                    >
                                    <div class="player-avatar-initials" style="display: none; font-size: 0.85rem;">${escHtml(initials)}</div>
                                ` : `
                                    <div class="player-avatar-initials" style="font-size: 0.85rem;">${escHtml(initials)}</div>
                                `}
                            </div>
                            <div class="trade-modal-player-meta">
                                <span class="trade-modal-player-name">${escHtml(pl.name)}</span>
                                <span class="trade-modal-player-sub">${escHtml(subInfo)}</span>
                            </div>
                        </div>
                        <div class="trade-modal-player-right">
                            <span class="pos-badge ${theme}">
                                <span class="pos-dot"></span>
                                ${escHtml(pl.pos_code || 'MID')}
                            </span>
                            <span class="trade-contract-pill">
                                ${isAlreadyInOtherSlot ? 'In Trade' : escHtml(pl.contract_label || '$1.0M')}
                            </span>
                        </div>
                    </button>
                </li>
            `;
        }).join('');
    }

    // Handles open player modal.
    function openPlayerModal(side, slotIndex = null) {
        if (!selectedPartnerTeamId) return;
        const targetTeam = side === 'left' ? userTeam : teamsById.get(selectedPartnerTeamId);
        if (!targetTeam || !modalBackdrop) return;

        activeModalSide = side;
        activeSlotIndex = slotIndex;
        activePosFilter = 'ALL';
        modalPosFilters.forEach((btn) => {
            btn.classList.toggle('active', btn.getAttribute('data-pos') === 'ALL');
        });
        if (modalSearchInput) modalSearchInput.value = '';

        if (modalTeamTag) {
            modalTeamTag.textContent = side === 'left' ? 'Your Club' : 'Trade Partner';
            modalTeamTag.className = 'card-tag ' + (side === 'left' ? 'tag-green' : 'tag-blue');
        }
        if (modalTitle) {
            const actionLabel = slotIndex === null ? 'Select Player' : 'Swap Player';
            modalTitle.textContent = `${actionLabel} — ${targetTeam.name}`;
        }

        renderModalPlayers();
        modalBackdrop.classList.add('is-open');
        modalBackdrop.setAttribute('aria-hidden', 'false');
        if (modalSearchInput) {
            setTimeout(() => modalSearchInput.focus(), 40);
        }
    }

    // Handles close player modal.
    function closePlayerModal() {
        if (!modalBackdrop) return;
        modalBackdrop.classList.remove('is-open');
        modalBackdrop.setAttribute('aria-hidden', 'true');
        activeModalSide = null;
        activeSlotIndex = null;
    }

    if (teamSelect) {
        teamSelect.addEventListener('change', () => {
            const nextTeamId = String(teamSelect.value || '').trim();
            if (nextTeamId !== selectedPartnerTeamId) {
                selectedPartnerTeamId = nextTeamId;
                selectedRightPlayers = [];
                if (!selectedPartnerTeamId) {
                    selectedLeftPlayers = [];
                }
                syncTilesUI();
            }
        });
    }

    // Handles attach list handlers.
    function attachListHandlers(listEl, side) {
        if (!listEl) return;

        listEl.addEventListener('click', (e) => {
            const clearBtn = e.target.closest('[data-clear-side]');
            if (clearBtn) {
                e.stopPropagation();
                const idx = parseInt(clearBtn.getAttribute('data-clear-index') || '-1', 10);
                const arr = side === 'left' ? selectedLeftPlayers : selectedRightPlayers;
                if (idx >= 0 && idx < arr.length) {
                    arr.splice(idx, 1);
                    syncTilesUI();
                }
                return;
            }

            if (!selectedPartnerTeamId) return;

            const tileEl = e.target.closest('.squad-player-tile');
            if (!tileEl) return;

            if (tileEl.hasAttribute('data-slot-index')) {
                const idx = parseInt(tileEl.getAttribute('data-slot-index') || '0', 10);
                openPlayerModal(side, idx);
            } else if (tileEl.hasAttribute('data-open-slot')) {
                openPlayerModal(side, null);
            }
        });

        listEl.addEventListener('keydown', (e) => {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            if (e.target.closest('[data-clear-side]')) return;
            if (!selectedPartnerTeamId) return;

            const tileEl = e.target.closest('.squad-player-tile');
            if (!tileEl) return;
            e.preventDefault();

            if (tileEl.hasAttribute('data-slot-index')) {
                const idx = parseInt(tileEl.getAttribute('data-slot-index') || '0', 10);
                openPlayerModal(side, idx);
            } else if (tileEl.hasAttribute('data-open-slot')) {
                openPlayerModal(side, null);
            }
        });
    }

    attachListHandlers(leftTileList, 'left');
    attachListHandlers(rightTileList, 'right');

    if (modalPlayerList) {
        modalPlayerList.addEventListener('click', (e) => {
            const btn = e.target.closest('[data-pick-player-id]');
            if (!btn || btn.disabled || !activeModalSide) return;
            const pid = btn.getAttribute('data-pick-player-id');
            const targetTeam = activeModalSide === 'left' ? userTeam : teamsById.get(selectedPartnerTeamId);
            if (!targetTeam || !Array.isArray(targetTeam.players)) return;

            const chosen = targetTeam.players.find((p) => String(p.id) === String(pid));
            if (!chosen) return;

            const arr = activeModalSide === 'left' ? selectedLeftPlayers : selectedRightPlayers;
            if (activeSlotIndex !== null && activeSlotIndex >= 0 && activeSlotIndex < arr.length) {
                arr[activeSlotIndex] = chosen;
            } else {
                arr.push(chosen);
            }

            closePlayerModal();
            syncTilesUI();
        });
    }

    if (modalSearchInput) {
        modalSearchInput.addEventListener('input', renderModalPlayers);
    }

    modalPosFilters.forEach((btn) => {
        btn.addEventListener('click', () => {
            activePosFilter = btn.getAttribute('data-pos') || 'ALL';
            modalPosFilters.forEach((b) => b.classList.toggle('active', b === btn));
            renderModalPlayers();
        });
    });

    if (modalCloseBtn) {
        modalCloseBtn.addEventListener('click', closePlayerModal);
    }

    if (modalBackdrop) {
        modalBackdrop.addEventListener('click', (e) => {
            if (e.target === modalBackdrop) closePlayerModal();
        });
    }

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && modalBackdrop && modalBackdrop.classList.contains('is-open')) {
            closePlayerModal();
        }
    });

    if (finalizeTradeBtn) {
        finalizeTradeBtn.addEventListener('click', async () => {
            if (isFinalizing) return;

            const partnerTeam = selectedPartnerTeamId ? teamsById.get(selectedPartnerTeamId) : null;
            if (!partnerTeam || selectedLeftPlayers.length === 0 || selectedRightPlayers.length === 0) {
                if (finalizeStatus) {
                    finalizeStatus.classList.remove('is-success');
                    finalizeStatus.classList.add('is-error');
                    finalizeStatus.textContent = 'Select at least one player from each team.';
                }
                return;
            }

            const leftResult = getBudgetResult(userTeam, selectedLeftPlayers, selectedRightPlayers);
            const rightResult = getBudgetResult(partnerTeam, selectedRightPlayers, selectedLeftPlayers);
            if ((leftResult && leftResult.isOverBudget) || (rightResult && rightResult.isOverBudget)) {
                if (finalizeStatus) {
                    finalizeStatus.classList.remove('is-success');
                    finalizeStatus.classList.add('is-error');
                    finalizeStatus.textContent = 'Trade rejected: one team would go over budget.';
                }
                return;
            }

            const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') || '';
            isFinalizing = true;
            finalizeTradeBtn.disabled = true;
            finalizeTradeBtn.textContent = 'Finalizing...';
            if (finalizeStatus) {
                finalizeStatus.classList.remove('is-error', 'is-success');
                finalizeStatus.textContent = 'Finalizing trade and registering updated squad...';
            }

            try {
                const response = await fetch('/api/trade/finalize', {
                    method: 'POST',
                    credentials: 'same-origin',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': csrfToken,
                    },
                    body: JSON.stringify({
                        league_code: finalizeTradeBtn.dataset.leagueCode || '',
                        partner_team_id: selectedPartnerTeamId,
                        left_player_ids: selectedLeftPlayers.map((player) => player.id),
                        right_player_ids: selectedRightPlayers.map((player) => player.id),
                    }),
                });
                let data = {};
                const responseText = await response.text();
                try {
                    data = responseText ? JSON.parse(responseText) : {};
                } catch (_) {
                    if (!response.ok) {
                        throw new Error('The trade server returned an unexpected response.');
                    }
                }
                if (!response.ok) {
                    if (Array.isArray(data.trade_teams)) {
                        hydrateTeams(data.trade_teams);
                    }
                    throw new Error(data.error || 'Unable to finalize trade.');
                }

                if (Array.isArray(data.trade_teams)) {
                    hydrateTeams(data.trade_teams);
                }
                if (finalizeStatus) {
                    finalizeStatus.classList.remove('is-error');
                    finalizeStatus.classList.add('is-success');
                    finalizeStatus.textContent = data.message || 'Trade finalized! Redirecting to your team...';
                }
                const targetUrl = data.redirect_url || finalizeTradeBtn.dataset.teamUrl || '/team';
                window.location.assign(targetUrl);
            } catch (err) {
                isFinalizing = false;
                finalizeTradeBtn.textContent = 'Finalize Trade';
                syncTilesUI();
                if (finalizeStatus) {
                    finalizeStatus.classList.remove('is-success');
                    finalizeStatus.classList.add('is-error');
                    finalizeStatus.textContent = err.message || 'Unable to finalize trade.';
                }
            }
        });
    }

    syncTilesUI();
})();
