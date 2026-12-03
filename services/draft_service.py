# Manages draft state and player selections.
import copy

from flask import has_request_context, request, session
from flask_security import current_user
from sqlalchemy.orm.attributes import flag_modified

from constants import (
    CONTRACT_VALUE_RANGE_LABEL,
    DEFAULT_BOT_TEAM_NAMES,
    DEFAULT_TEAM_BUDGET,
    FALLBACK_FIRST_DIVISION_LEAGUES,
    MIN_PLAYER_CONTRACT_VALUE,
    ROSTER_SLOTS_TEMPLATE,
)
from extensions import db
from models import League
from services.contract_service import (
    CONTRACT_VALUATION_VERSION,
    format_contract_value,
)
from services.league_service import (
    build_league_teams,
    calculate_roster_spent_budget,
    calculate_squad_spent_budget,
    format_budget_millions,
    get_user_leagues,
    load_leagues,
    normalize_chosen_leagues,
    normalize_team_budget,
    save_leagues,
    sync_teams_chosen_leagues,
    upgrade_draft_state_contracts,
)


# Handles build round 1 draft order.
def build_round_1_draft_order(
    teams: list[dict],
    chosen_leagues: list[dict],
    team_budget: int = DEFAULT_TEAM_BUDGET,
    rosters: dict[str, list[dict]] | None = None,
    draft_state: dict | None = None,
) -> list[dict]:
    # Places up to 3 bots before player. Makes better experience when drafting.
    synced_teams = sync_teams_chosen_leagues(teams, chosen_leagues, team_budget=team_budget, rosters=rosters, draft_state=draft_state)
    user_team = next((t for t in synced_teams if t.get("is_user")), None)
    bot_teams = [t for t in synced_teams if not t.get("is_user")]

    if not user_team:
        return synced_teams

    bots_before = min(3, len(bot_teams))
    ordered = [*bot_teams[:bots_before], user_team, *bot_teams[bots_before:]]
    for idx, tm in enumerate(ordered, start=1):
        tm["draft_order_slot"] = idx
        tm["avatar"] = "YOU" if tm.get("is_user") else ""
    return ordered


# Handles refresh draft order budgets.
def refresh_draft_order_budgets(draft_state: dict) -> list[dict]:
    chosen_leagues = draft_state.get("chosen_leagues") or []
    team_budget = normalize_team_budget(draft_state.get("team_budget"))
    rosters = draft_state.get("rosters") if isinstance(draft_state.get("rosters"), dict) else {}
    synced_order = sync_teams_chosen_leagues(
        draft_state.get("round_1_order") or [],
        chosen_leagues,
        team_budget=team_budget,
        rosters=rosters,
        draft_state=draft_state,
    )
    for idx, tm in enumerate(synced_order, start=1):
        tm["draft_order_slot"] = idx
        tm["avatar"] = "YOU" if tm.get("is_user") else ""
    draft_state["round_1_order"] = synced_order
    return synced_order


# Handles get team remaining budget.
def get_team_remaining_budget(draft_state: dict, team: dict) -> int:
    max_b = normalize_team_budget(draft_state.get("team_budget") or team.get("max_budget"))
    spent_b = calculate_squad_spent_budget(draft_state, str(team.get("id")))
    return max(0, max_b - spent_b)


# Handles get team for pick index.
def get_team_for_pick_index(round_1_order: list[dict], pick_index: int) -> tuple[int, int, str, dict]:
    total_teams = len(round_1_order)
    round_num = (pick_index // total_teams) + 1
    pick_in_round = (pick_index % total_teams) + 1
    # This runs when the draft round % 2 equals 1.
    if round_num % 2 == 1:
        team = round_1_order[pick_in_round - 1]
    else:
        team = round_1_order[total_teams - pick_in_round]
    pick_label = f"{round_num}.{pick_in_round:02d}"
    return round_num, pick_in_round, pick_label, team


# Handles build empty rosters.
def build_empty_rosters(teams: list[dict]) -> dict[str, list[dict]]:
    rosters: dict[str, list[dict]] = {}
    for tm in teams:
        tid = str(tm["id"])
        rosters[tid] = [
            {
                "slot": slot_def["slot"],
                "pos_code": slot_def["pos_code"],
                "player": None,
                "round": None,
                "pick_label": None,
                "acquired_via": None,
            }
            for slot_def in ROSTER_SLOTS_TEMPLATE
        ]
    return rosters


# Handles find open slot for player.
def find_open_slot_for_player(team_roster: list[dict], pos_code: str) -> dict | None:
    for slot_entry in team_roster:
        # This runs when slot entry['pos code'] == pos code and slot entry['player'] is missing.
        if slot_entry["pos_code"] == pos_code and slot_entry["player"] is None:
            return slot_entry
    return None


# Handles get open pos codes.
def get_open_pos_codes(team_roster: list[dict]) -> set[str]:
    return {slot_entry["pos_code"] for slot_entry in team_roster if slot_entry["player"] is None}


# Handles choose player for bot.
def choose_player_for_bot(
    bot_team: dict,
    available_players: list[dict],
    team_roster: list[dict],
    picks_so_far: list[dict],
    chosen_leagues: list[dict],
    remaining_budget: int | None = None,
) -> dict | None:
    open_positions = get_open_pos_codes(team_roster)
    if not open_positions:
        return None

    open_slots_count = sum(1 for slot_entry in team_roster if slot_entry["player"] is None)

    affordable_players = available_players
    # This runs when the remaining budget is available.
    if remaining_budget is not None:
        min_reserve = max(0, (open_slots_count - 1) * MIN_PLAYER_CONTRACT_VALUE)
        max_this_pick = max(0, remaining_budget - min_reserve)
        reserved_affordable = [
            p for p in available_players
            if p.get("pos_code") in open_positions
            and int(p.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) <= max_this_pick
        ]
        # This runs when a reserved player is affordable.
        if reserved_affordable:
            affordable_players = reserved_affordable
        else:
            affordable_players = [
                p for p in available_players
                if int(p.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) <= remaining_budget
            ]
        if not affordable_players:
            return None

    allowed_league_ids = set(
        str(lid)
        for lid in (bot_team.get("eligible_league_ids") or [lg["id"] for lg in chosen_leagues])
    )

    eligible_candidates = [
        p for p in affordable_players
        if str(p.get("league_id")) in allowed_league_ids and p.get("pos_code") in open_positions
    ]
    if not eligible_candidates:
        eligible_candidates = [p for p in affordable_players if p.get("pos_code") in open_positions]
    if not eligible_candidates:
        return None

    league_pick_counts: dict[str, int] = {str(lid): 0 for lid in allowed_league_ids}
    for pk in picks_so_far:
        player = pk.get("player") or {}
        player_league_id = str(player.get("league_id") or "")
        # This runs when player lid is included in league pick counts.
        if player_league_id in league_pick_counts:
            league_pick_counts[player_league_id] += 1

    # Creates a score of a player for the bot to decide player value.
    def _score_candidate(cand: dict) -> float:
        base_pts = float(cand.get("proj_pts") or 0.0)
        diversity_pen = league_pick_counts.get(str(cand.get("league_id")), 0) * 3.5
        budget_cap_penalty = 0.0

        # checks budget and team space. Modifies budget cap penalty
        if remaining_budget is not None and open_slots_count > 1:
            cost = int(cand.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
            share = cost / max(1, remaining_budget)
            # checks if share is bigger than 45%
            if share > 0.45:
                budget_cap_penalty = (share - 0.45) * 85.0
        return base_pts - diversity_pen - budget_cap_penalty

    top_window = eligible_candidates[: min(24, len(eligible_candidates))]
    best_candidate = max(top_window, key=_score_candidate)
    return best_candidate


# Handles record pick on state.
def record_pick_on_state(draft_state: dict, team: dict, player: dict, round_num: int, pick_in_round: int, pick_label: str) -> None:
    team_id = str(team["id"])
    team_roster = draft_state["rosters"].setdefault(
        team_id,
        [{"slot": s["slot"], "pos_code": s["pos_code"], "player": None, "round": None, "pick_label": None, "acquired_via": None} for s in ROSTER_SLOTS_TEMPLATE],
    )
    enriched_player = dict(player)
    enriched_player["contract_value"] = int(enriched_player.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
    enriched_player["contract_label"] = enriched_player.get("contract_label") or format_contract_value(enriched_player["contract_value"])

    open_slot = find_open_slot_for_player(team_roster, enriched_player["pos_code"])
    # This runs when open slot is missing.
    if open_slot is None:
        open_slot = next((s for s in team_roster if s["player"] is None), None)

    slot_name = open_slot["slot"] if open_slot else enriched_player["pos_code"]
    # This runs when open slot is available.
    if open_slot is not None:
        open_slot["player"] = enriched_player
        open_slot["round"] = round_num
        open_slot["pick_label"] = pick_label
        open_slot["acquired_via"] = "draft"

    overall_pick = draft_state["current_pick_index"] + 1
    draft_state["picks"].append({
        "overall_pick": overall_pick,
        "round": round_num,
        "pick_in_round": pick_in_round,
        "pick_label": pick_label,
        "team_id": team_id,
        "team_name": team["name"],
        "manager": team["manager"],
        "is_user": bool(team.get("is_user")),
        "avatar": "YOU" if team.get("is_user") else "",
        "player": enriched_player,
        "slot_filled": slot_name,
        "passed": False,
        "pass_reason": None,
        "contract_value": enriched_player["contract_value"],
        "contract_label": enriched_player["contract_label"],
    })
    draft_state["current_pick_index"] = overall_pick
    refresh_draft_order_budgets(draft_state)


# Handles record passed pick on state.
def record_passed_pick_on_state(
    draft_state: dict,
    team: dict,
    round_num: int,
    pick_in_round: int,
    pick_label: str,
    pass_reason: str = "Budget Cap Reached",
) -> None:
    tid = str(team["id"])
    overall_pick = draft_state["current_pick_index"] + 1
    draft_state["picks"].append({
        "overall_pick": overall_pick,
        "round": round_num,
        "pick_in_round": pick_in_round,
        "pick_label": pick_label,
        "team_id": tid,
        "team_name": team["name"],
        "manager": team["manager"],
        "is_user": bool(team.get("is_user")),
        "avatar": "YOU" if team.get("is_user") else "",
        "player": None,
        "slot_filled": None,
        "passed": True,
        "pass_reason": pass_reason,
        "contract_value": 0,
        "contract_label": "$0.0M",
    })
    draft_state["current_pick_index"] = overall_pick
    refresh_draft_order_budgets(draft_state)


# Handles advance bots until user turn.
def advance_bots_until_user_turn(draft_state: dict, player_pool: list[dict], chosen_leagues: list[dict]) -> list[dict]:
    """Automatically execute AI bot picks (and pass budget-capped picks) until it is an actionable user turn or draft completes."""
    round_1_order = draft_state["round_1_order"]
    total_teams = len(round_1_order)
    total_picks = draft_state["total_rounds"] * total_teams
    drafted_ids = {pk["player"]["id"] for pk in draft_state["picks"] if isinstance(pk.get("player"), dict)}
    new_bot_picks = []

    while draft_state["current_pick_index"] < total_picks:
        round_num, pick_in_round, pick_label, on_clock_team = get_team_for_pick_index(
            round_1_order, draft_state["current_pick_index"]
        )
        available = [p for p in player_pool if p["id"] not in drafted_ids]
        team_roster = draft_state["rosters"].get(str(on_clock_team["id"]), [])
        open_positions = get_open_pos_codes(team_roster)
        rem_budget = get_team_remaining_budget(draft_state, on_clock_team)

        # This runs when on clock team.get('is user').
        if on_clock_team.get("is_user"):
            allowed_lids = set(
                str(lid) for lid in (on_clock_team.get("eligible_league_ids") or draft_state.get("chosen_league_ids") or [])
            )
            open_pos_candidates = [
                p for p in available
                if str(p.get("league_id")) in allowed_lids and p.get("pos_code") in open_positions
            ]
            has_affordable_option = any(
                int(p.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) <= rem_budget
                for p in open_pos_candidates
            )
            # This runs when has affordable option.
            if has_affordable_option:
                break
            reason = "Budget Cap Reached" if open_pos_candidates else "Roster Full"
            record_passed_pick_on_state(draft_state, on_clock_team, round_num, pick_in_round, pick_label, pass_reason=reason)
            continue

        chosen_player = choose_player_for_bot(
            on_clock_team,
            available,
            team_roster,
            draft_state["picks"],
            chosen_leagues,
            remaining_budget=rem_budget,
        )
        if not chosen_player:
            reason = "Budget Cap Reached" if open_positions else "Roster Full"
            record_passed_pick_on_state(draft_state, on_clock_team, round_num, pick_in_round, pick_label, pass_reason=reason)
            new_bot_picks.append(draft_state["picks"][-1])
            continue

        record_pick_on_state(draft_state, on_clock_team, chosen_player, round_num, pick_in_round, pick_label)
        drafted_ids.add(chosen_player["id"])
        new_bot_picks.append(draft_state["picks"][-1])

    draft_state["is_complete"] = draft_state["current_pick_index"] >= total_picks
    refresh_draft_order_budgets(draft_state)
    return new_bot_picks


# Handles save league draft state.
def save_league_draft_state(league_code: str, draft_state: dict) -> None:
    if not league_code:
        return
    state_snapshot = copy.deepcopy(draft_state)
    team_budget = normalize_team_budget(state_snapshot.get("team_budget"))
    chosen_leagues = state_snapshot.get("chosen_leagues") or []
    rosters = state_snapshot.get("rosters") if isinstance(state_snapshot.get("rosters"), dict) else {}

    all_leagues = load_leagues()
    # This runs when league code is included in the available leagues and the available leagues[league code] has the expected dict format.
    if league_code in all_leagues and isinstance(all_leagues[league_code], dict):
        all_leagues[league_code]["draft_state"] = copy.deepcopy(state_snapshot)
        all_leagues[league_code]["team_budget"] = team_budget
        # This runs when the available leagues[league code].get('teams') has the expected list format.
        if isinstance(all_leagues[league_code].get("teams"), list):
            all_leagues[league_code]["teams"] = sync_teams_chosen_leagues(
                all_leagues[league_code]["teams"],
                chosen_leagues,
                team_budget=team_budget,
                rosters=rosters,
                draft_state=state_snapshot,
            )
        save_leagues(all_leagues)

    dbl = League.query.filter_by(code=str(league_code)).first()
    # This runs when dbl is available.
    if dbl is not None:
        dbl.draft_state = copy.deepcopy(state_snapshot)
        flag_modified(dbl, "draft_state")
        dbl.team_budget = team_budget
        # This runs when dbl.teams has the expected list format.
        if isinstance(dbl.teams, list):
            dbl.teams = sync_teams_chosen_leagues(
                dbl.teams,
                chosen_leagues,
                team_budget=team_budget,
                rosters=rosters,
                draft_state=state_snapshot,
            )
            flag_modified(dbl, "teams")
        db.session.commit()

    # This runs when has request context().
    if has_request_context():
        session.pop("league_config", None)


# Handles get or init draft state.
def get_or_init_draft_state(league_config: dict, player_pool: list[dict], force_reset: bool = False) -> dict:
    chosen_leagues = normalize_chosen_leagues(league_config.get("leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])
    chosen_league_ids = [lg["id"] for lg in chosen_leagues]
    team_budget = normalize_team_budget(league_config.get("team_budget"))
    teams = sync_teams_chosen_leagues(league_config.get("teams") or [], chosen_leagues, team_budget=team_budget)
    round_1_order = build_round_1_draft_order(teams, chosen_leagues, team_budget=team_budget)

    existing = league_config.get("draft_state")
    # and selected league equals the selected league identifiers
    # and existing.get('round 1 order') has the expected list format and length equals the number of round 1 order
    # and existing.get('rosters') has the expected dict format and existing pick has the expected list format.
    if (
        not force_reset
        and isinstance(existing, dict)
        and existing.get("chosen_league_ids") == chosen_league_ids
        and isinstance(existing.get("round_1_order"), list)
        and len(existing.get("round_1_order")) == len(round_1_order)
        and isinstance(existing.get("rosters"), dict)
        and isinstance(existing.get("picks"), list)
    ):
        cloned = copy.deepcopy(existing)
        cloned["chosen_leagues"] = chosen_leagues
        cloned["chosen_league_ids"] = chosen_league_ids
        cloned["team_budget"] = team_budget
        migrated = upgrade_draft_state_contracts(
            cloned,
            chosen_leagues,
            total_teams=len(round_1_order),
        )
        cloned["round_1_order"] = build_round_1_draft_order(
            teams,
            chosen_leagues,
            team_budget=team_budget,
            rosters=cloned.get("rosters"),
            draft_state=cloned,
        )
        if migrated and league_config.get("code") and str(league_config.get("code")) != "DEMO":
            save_league_draft_state(str(league_config.get("code")), cloned)
        return cloned

    empty_rosters = build_empty_rosters(round_1_order)
    draft_state = {
        "league_code": league_config.get("code"),
        "league_name": league_config.get("name"),
        "team_budget": team_budget,
        "chosen_league_ids": chosen_league_ids,
        "chosen_leagues": chosen_leagues,
        "total_rounds": len(ROSTER_SLOTS_TEMPLATE),
        "total_teams": len(round_1_order),
        "round_1_order": build_round_1_draft_order(teams, chosen_leagues, team_budget=team_budget, rosters=empty_rosters),
        "current_pick_index": 0,
        "picks": [],
        "post_draft_signings": [],
        "rosters": empty_rosters,
        "is_complete": False,
        "contract_valuation_version": CONTRACT_VALUATION_VERSION,
    }

    # Run opening bot picks before the user's first turn so bots immediately draft from chosen leagues
    advance_bots_until_user_turn(draft_state, player_pool, chosen_leagues)
    save_league_draft_state(str(league_config.get("code") or ""), draft_state)
    return draft_state


# Handles resolve active league for draft.
def resolve_active_league_for_draft() -> tuple[dict, list[dict]]:
    """Resolve the active league (and all user leagues) for the draft room."""
    user_leagues = get_user_leagues(current_user) if getattr(current_user, "is_authenticated", False) else []
    requested_code = (request.args.get("league") or session.get("active_league_code") or "").strip()

    active_league = None
    # This runs when the user leagues.
    if user_leagues:
        active_league = next(
            (lg for lg in user_leagues if str(lg["code"]) == str(requested_code)),
            user_leagues[0],
        )
        session["active_league_code"] = active_league["code"]
    else:
        all_leagues = load_leagues()
        # This runs when a league code and the available league codes has the expected dict format.
        if requested_code and isinstance(all_leagues.get(requested_code), dict):
            active_league = all_leagues[requested_code]
        # This runs when the available leagues.
        elif all_leagues:
            first_code = next(iter(all_leagues))
            active_league = all_leagues[first_code]

    session.pop("league_config", None)

    # This runs when no active league is selected.
    if not active_league:
        default_leagues = normalize_chosen_leagues([FALLBACK_FIRST_DIVISION_LEAGUES[6], FALLBACK_FIRST_DIVISION_LEAGUES[2], FALLBACK_FIRST_DIVISION_LEAGUES[0]])
        default_bots = DEFAULT_BOT_TEAM_NAMES[:7]
        default_teams = build_league_teams("Your Club FC", default_bots, "Manager", default_leagues, team_budget=DEFAULT_TEAM_BUDGET)
        active_league = {
            "id": 0,
            "code": "DEMO",
            "name": "Opening Call-Ups League",
            "creator_username": "Manager",
            "bot_count": 7,
            "team_budget": DEFAULT_TEAM_BUDGET,
            "team_budget_millions": int(round(DEFAULT_TEAM_BUDGET / 1_000_000)),
            "team_budget_label": format_budget_millions(DEFAULT_TEAM_BUDGET),
            "user_team_name": "Your Club FC",
            "bot_team_names": default_bots,
            "team_names": ["Your Club FC", *default_bots],
            "teams": default_teams,
            "leagues": default_leagues,
            "eligible_league_ids": [lg["id"] for lg in default_leagues],
            "draft_state": None,
        }
    else:
        chosen_leagues = normalize_chosen_leagues(active_league.get("leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])
        team_budget = normalize_team_budget(active_league.get("team_budget"))
        ds_obj = active_league.get("draft_state") if isinstance(active_league.get("draft_state"), dict) else None
        rosters_map = ds_obj.get("rosters") if ds_obj else None
        active_league["team_budget"] = team_budget
        active_league["team_budget_millions"] = int(round(team_budget / 1_000_000))
        active_league["team_budget_label"] = format_budget_millions(team_budget)
        active_league["leagues"] = chosen_leagues
        active_league["eligible_league_ids"] = [lg["id"] for lg in chosen_leagues]
        active_league["teams"] = sync_teams_chosen_leagues(
            active_league.get("teams") or [],
            chosen_leagues,
            team_budget=team_budget,
            rosters=rosters_map,
            draft_state=ds_obj,
        )

    return active_league, user_leagues


# Handles build draft payload.
def build_draft_payload(active_league: dict, draft_state: dict, player_pool: list[dict]) -> dict:
    refresh_draft_order_budgets(draft_state)

    taken_ids = set()
    for pk in draft_state.get("picks", []):
        # This runs when a draft has the expected dict format and a draft is available.
        if isinstance(pk.get("player"), dict) and pk["player"].get("id") is not None:
            taken_ids.add(pk["player"]["id"])
    for bucket_key in ("rosters", "bench_rosters", "taxi_rosters"):
        for t_slots in (draft_state.get(bucket_key) or {}).values():
            # This runs when t slots has the expected list format.
            if isinstance(t_slots, list):
                for s_item in t_slots:
                    # This runs when s item has the expected dict format and s has the expected dict format and s is available.
                    if isinstance(s_item, dict) and isinstance(s_item.get("player"), dict) and s_item["player"].get("id") is not None:
                        taken_ids.add(s_item["player"]["id"])

    available_players = []
    for p in player_pool:
        if p["id"] not in taken_ids:
            enriched_p = dict(p)
            enriched_p["contract_value"] = int(enriched_p.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
            enriched_p["contract_label"] = enriched_p.get("contract_label") or format_contract_value(enriched_p["contract_value"])
            available_players.append(enriched_p)

    round_1_order = draft_state["round_1_order"]
    total_teams = len(round_1_order)
    total_picks = draft_state["total_rounds"] * total_teams
    curr_idx = draft_state["current_pick_index"]

    # This runs when the current draft position is less than the total number of draft picks.
    if curr_idx < total_picks:
        curr_round, curr_pick_in_round, curr_pick_label, on_clock_team = get_team_for_pick_index(round_1_order, curr_idx)
    else:
        curr_round = draft_state["total_rounds"]
        curr_pick_in_round = total_teams
        curr_pick_label = f"{curr_round}.{curr_pick_in_round:02d}"
        on_clock_team = next((t for t in round_1_order if t.get("is_user")), round_1_order[0])

    # This runs when the current draft position + 1 is less than the total number of draft picks.
    if curr_idx + 1 < total_picks:
        _, _, next_pick_label, up_next_team = get_team_for_pick_index(round_1_order, curr_idx + 1)
    else:
        next_pick_label = "Done"
        up_next_team = None

    # Build current round board rows
    round_start_idx = (curr_round - 1) * total_teams
    picks_by_overall = {pk["overall_pick"]: pk for pk in draft_state["picks"]}
    current_round_board = []
    for offset in range(total_teams):
        p_idx = round_start_idx + offset
        r_num, p_in_r, p_label, tm = get_team_for_pick_index(round_1_order, p_idx)
        completed_pick = picks_by_overall.get(p_idx + 1)
        # This runs when the completed draft pick.
        if completed_pick:
            # This runs when the completed draft pick.get('passed').
            if completed_pick.get("passed"):
                row_status = "passed"
                status_text = completed_pick.get("pass_reason") or "Passed"
            else:
                row_status = "completed"
                status_text = "Locked In"
        elif p_idx == curr_idx and not draft_state["is_complete"]:
            row_status = "active"
            status_text = "On The Clock"
        elif p_idx == curr_idx + 1 and not draft_state["is_complete"]:
            row_status = "next"
            status_text = "Up Next"
        # This runs when offset equals total teams - 1.
        elif offset == total_teams - 1:
            row_status = "queued"
            status_text = "Snake Turn"
        else:
            row_status = "queued"
            status_text = "Queued"

        current_round_board.append({
            "overall_pick": p_idx + 1,
            "round": r_num,
            "pick_in_round": p_in_r,
            "pick_label": p_label,
            "team": tm,
            "pick": completed_pick,
            "row_status": row_status,
            "status_text": status_text,
        })

    user_roster = draft_state["rosters"].get("user", [])
    open_user_positions = list(get_open_pos_codes(user_roster))
    team_budget = normalize_team_budget(draft_state.get("team_budget") or active_league.get("team_budget"))
    user_team_obj = next((t for t in round_1_order if t.get("is_user")), None)
    user_max_b = normalize_team_budget(user_team_obj.get("max_budget") if user_team_obj else team_budget)
    user_spent_b = calculate_squad_spent_budget(draft_state, "user")
    user_rem_b = max(0, user_max_b - user_spent_b)

    allowed_user_lids = {
        str(lid)
        for lid in ((user_team_obj.get("eligible_league_ids") if user_team_obj else None) or draft_state.get("chosen_league_ids") or [])
    }
    eligible_open_costs = [
        int(p["contract_value"])
        for p in available_players
        if p.get("pos_code") in open_user_positions
        and (not allowed_user_lids or str(p.get("league_id")) in allowed_user_lids)
    ]
    min_available_contract = min(eligible_open_costs) if eligible_open_costs else MIN_PLAYER_CONTRACT_VALUE
    can_afford_pick = (user_rem_b >= min_available_contract) if eligible_open_costs else (user_rem_b >= MIN_PLAYER_CONTRACT_VALUE)

    return {
        "league": {
            "code": active_league.get("code"),
            "name": active_league.get("name"),
            "user_team_name": active_league.get("user_team_name"),
            "bot_count": active_league.get("bot_count"),
            "total_teams": total_teams,
            "team_budget": team_budget,
            "team_budget_label": format_budget_millions(team_budget),
            "min_contract_value": MIN_PLAYER_CONTRACT_VALUE,
            "contract_range_label": CONTRACT_VALUE_RANGE_LABEL,
            "placeholder_contract_value": MIN_PLAYER_CONTRACT_VALUE,
            "placeholder_contract_label": CONTRACT_VALUE_RANGE_LABEL,
            "chosen_leagues": draft_state["chosen_leagues"],
            "eligible_league_ids": draft_state["chosen_league_ids"],
            "teams": round_1_order,
        },
        "status": {
            "is_complete": draft_state["is_complete"],
            "current_pick_index": curr_idx,
            "overall_pick": min(curr_idx + 1, total_picks),
            "total_picks": total_picks,
            "current_round": curr_round,
            "total_rounds": draft_state["total_rounds"],
            "pick_in_round": curr_pick_in_round,
            "pick_label": curr_pick_label,
            "on_the_clock": on_clock_team,
            "up_next": up_next_team,
            "next_pick_label": next_pick_label,
            "open_user_positions": open_user_positions,
            "user_budget": {
                "max_budget": user_max_b,
                "spent_budget": user_spent_b,
                "remaining_budget": user_rem_b,
                "max_budget_label": format_budget_millions(user_max_b),
                "spent_budget_label": format_budget_millions(user_spent_b),
                "remaining_budget_label": format_budget_millions(user_rem_b),
                "min_available_contract": min_available_contract,
                "can_afford_pick": can_afford_pick,
            },
        },
        "current_round_board": current_round_board,
        "all_picks": draft_state["picks"],
        "rosters": draft_state["rosters"],
        "available_players": available_players,
    }
