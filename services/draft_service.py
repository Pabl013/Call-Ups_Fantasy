from flask import request, session
from flask_security import current_user

from constants import (
    DEFAULT_BOT_TEAM_NAMES,
    FALLBACK_FIRST_DIVISION_LEAGUES,
    ROSTER_SLOTS_TEMPLATE,
)
from extensions import db
from models import League
from services.league_service import (
    build_league_teams,
    get_user_leagues,
    load_leagues,
    normalize_chosen_leagues,
    save_leagues,
    sync_teams_chosen_leagues,
)


def build_round_1_draft_order(teams: list[dict], chosen_leagues: list[dict]) -> list[dict]:
    """Place up to 3 bots before the user in Round 1 so opening bot picks from chosen leagues appear immediately."""
    synced_teams = sync_teams_chosen_leagues(teams, chosen_leagues)
    user_team = next((t for t in synced_teams if t.get("is_user")), None)
    bot_teams = [t for t in synced_teams if not t.get("is_user")]

    if not user_team:
        return synced_teams

    bots_before = min(3, len(bot_teams))
    ordered = [*bot_teams[:bots_before], user_team, *bot_teams[bots_before:]]
    for idx, tm in enumerate(ordered, start=1):
        tm["draft_order_slot"] = idx
        if tm.get("is_user"):
            tm["avatar"] = "YOU"
        else:
            bot_num = str(tm.get("id") or "").replace("bot_", "") or str(idx)
            tm["avatar"] = f"B{bot_num}"
    return ordered


def get_team_for_pick_index(round_1_order: list[dict], pick_index: int) -> tuple[int, int, str, dict]:
    """Return (round_num, pick_in_round, pick_label, team_dict) for a 0-based overall pick index using snake order."""
    total_teams = len(round_1_order)
    round_num = (pick_index // total_teams) + 1
    pick_in_round = (pick_index % total_teams) + 1
    if round_num % 2 == 1:
        team = round_1_order[pick_in_round - 1]
    else:
        team = round_1_order[total_teams - pick_in_round]
    pick_label = f"{round_num}.{pick_in_round:02d}"
    return round_num, pick_in_round, pick_label, team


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
            }
            for slot_def in ROSTER_SLOTS_TEMPLATE
        ]
    return rosters


def find_open_slot_for_player(team_roster: list[dict], pos_code: str) -> dict | None:
    for slot_entry in team_roster:
        if slot_entry["pos_code"] == pos_code and slot_entry["player"] is None:
            return slot_entry
    return None


def get_open_pos_codes(team_roster: list[dict]) -> set[str]:
    return {slot_entry["pos_code"] for slot_entry in team_roster if slot_entry["player"] is None}


def choose_player_for_bot(
    bot_team: dict,
    available_players: list[dict],
    team_roster: list[dict],
    picks_so_far: list[dict],
    chosen_leagues: list[dict],
) -> dict | None:
    """Select the best available player for an AI bot from the bot's accessible chosen leagues."""
    open_positions = get_open_pos_codes(team_roster)
    if not open_positions:
        return None

    # Every bot in the league has access to all chosen leagues from the new league creation
    allowed_league_ids = set(
        str(lid)
        for lid in (bot_team.get("eligible_league_ids") or [lg["id"] for lg in chosen_leagues])
    )

    eligible_candidates = [
        p for p in available_players
        if str(p.get("league_id")) in allowed_league_ids and p.get("pos_code") in open_positions
    ]
    if not eligible_candidates:
        eligible_candidates = [p for p in available_players if p.get("pos_code") in open_positions]
    if not eligible_candidates:
        return available_players[0] if available_players else None

    # Count how many times each chosen league has been picked so bots actively draw from all chosen leagues
    league_pick_counts: dict[str, int] = {str(lid): 0 for lid in allowed_league_ids}
    for pk in picks_so_far:
        pl = pk.get("player") or {}
        pl_lid = str(pl.get("league_id") or "")
        if pl_lid in league_pick_counts:
            league_pick_counts[pl_lid] += 1

    # Evaluate top candidates with a slight diversity bonus for less-drafted chosen leagues
    top_window = eligible_candidates[: min(18, len(eligible_candidates))]
    best_candidate = max(
        top_window,
        key=lambda cand: float(cand.get("proj_pts") or 0.0) - (league_pick_counts.get(str(cand.get("league_id")), 0) * 3.5),
    )
    return best_candidate


def record_pick_on_state(draft_state: dict, team: dict, player: dict, round_num: int, pick_in_round: int, pick_label: str) -> None:
    tid = str(team["id"])
    team_roster = draft_state["rosters"].setdefault(
        tid,
        [{"slot": s["slot"], "pos_code": s["pos_code"], "player": None, "round": None, "pick_label": None} for s in ROSTER_SLOTS_TEMPLATE],
    )
    open_slot = find_open_slot_for_player(team_roster, player["pos_code"])
    if open_slot is None:
        open_slot = next((s for s in team_roster if s["player"] is None), None)

    slot_name = open_slot["slot"] if open_slot else player["pos_code"]
    if open_slot is not None:
        open_slot["player"] = player
        open_slot["round"] = round_num
        open_slot["pick_label"] = pick_label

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
        "avatar": team.get("avatar") or ("YOU" if team.get("is_user") else "BOT"),
        "player": player,
        "slot_filled": slot_name,
    })
    draft_state["current_pick_index"] = overall_pick


def advance_bots_until_user_turn(draft_state: dict, player_pool: list[dict], chosen_leagues: list[dict]) -> list[dict]:
    """Automatically execute AI bot picks from the chosen leagues until it is the user's turn or draft completes."""
    round_1_order = draft_state["round_1_order"]
    total_teams = len(round_1_order)
    total_picks = draft_state["total_rounds"] * total_teams
    drafted_ids = {pk["player"]["id"] for pk in draft_state["picks"] if pk.get("player")}
    new_bot_picks = []

    while draft_state["current_pick_index"] < total_picks:
        round_num, pick_in_round, pick_label, on_clock_team = get_team_for_pick_index(
            round_1_order, draft_state["current_pick_index"]
        )
        if on_clock_team.get("is_user"):
            break

        available = [p for p in player_pool if p["id"] not in drafted_ids]
        team_roster = draft_state["rosters"].get(str(on_clock_team["id"]), [])
        chosen_player = choose_player_for_bot(
            on_clock_team,
            available,
            team_roster,
            draft_state["picks"],
            chosen_leagues,
        )
        if not chosen_player:
            break

        record_pick_on_state(draft_state, on_clock_team, chosen_player, round_num, pick_in_round, pick_label)
        drafted_ids.add(chosen_player["id"])
        new_bot_picks.append(draft_state["picks"][-1])

    draft_state["is_complete"] = draft_state["current_pick_index"] >= total_picks
    return new_bot_picks


def save_league_draft_state(league_code: str, draft_state: dict) -> None:
    if not league_code:
        return
    all_leagues = load_leagues()
    if league_code in all_leagues and isinstance(all_leagues[league_code], dict):
        all_leagues[league_code]["draft_state"] = draft_state
        save_leagues(all_leagues)

    dbl = League.query.filter_by(code=str(league_code)).first()
    if dbl is not None:
        dbl.draft_state = draft_state
        db.session.commit()

    if session.get("active_league_code") == league_code and isinstance(session.get("league_config"), dict):
        cfg = dict(session["league_config"])
        cfg["draft_state"] = draft_state
        session["league_config"] = cfg


def get_or_init_draft_state(league_config: dict, player_pool: list[dict], force_reset: bool = False) -> dict:
    chosen_leagues = normalize_chosen_leagues(league_config.get("leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])
    chosen_league_ids = [lg["id"] for lg in chosen_leagues]
    teams = sync_teams_chosen_leagues(league_config.get("teams") or [], chosen_leagues)
    round_1_order = build_round_1_draft_order(teams, chosen_leagues)

    existing = league_config.get("draft_state")
    if (
        not force_reset
        and isinstance(existing, dict)
        and existing.get("chosen_league_ids") == chosen_league_ids
        and isinstance(existing.get("round_1_order"), list)
        and len(existing.get("round_1_order")) == len(round_1_order)
        and isinstance(existing.get("rosters"), dict)
        and isinstance(existing.get("picks"), list)
    ):
        # Ensure every team in round_1_order still carries eligible_league_ids and eligible_leagues
        existing["chosen_leagues"] = chosen_leagues
        existing["chosen_league_ids"] = chosen_league_ids
        existing["round_1_order"] = build_round_1_draft_order(teams, chosen_leagues)
        return existing

    draft_state = {
        "league_code": league_config.get("code"),
        "league_name": league_config.get("name"),
        "chosen_league_ids": chosen_league_ids,
        "chosen_leagues": chosen_leagues,
        "total_rounds": len(ROSTER_SLOTS_TEMPLATE),
        "total_teams": len(round_1_order),
        "round_1_order": round_1_order,
        "current_pick_index": 0,
        "picks": [],
        "rosters": build_empty_rosters(round_1_order),
        "is_complete": False,
    }

    # Run opening bot picks before the user's first turn so bots immediately draft from chosen leagues
    advance_bots_until_user_turn(draft_state, player_pool, chosen_leagues)
    save_league_draft_state(str(league_config.get("code") or ""), draft_state)
    return draft_state


def resolve_active_league_for_draft() -> tuple[dict, list[dict]]:
    """Resolve the active league (and all user leagues) for the draft room."""
    user_leagues = get_user_leagues(current_user) if getattr(current_user, "is_authenticated", False) else []
    requested_code = (request.args.get("league") or session.get("active_league_code") or "").strip()

    active_league = None
    if user_leagues:
        active_league = next(
            (lg for lg in user_leagues if str(lg["code"]) == str(requested_code)),
            user_leagues[0],
        )
        session["active_league_code"] = active_league["code"]
        session["league_config"] = active_league
    elif isinstance(session.get("league_config"), dict):
        active_league = session["league_config"]
    else:
        all_leagues = load_leagues()
        if all_leagues:
            first_code = next(iter(all_leagues))
            active_league = all_leagues[first_code]

    if not active_league:
        default_leagues = normalize_chosen_leagues([FALLBACK_FIRST_DIVISION_LEAGUES[6], FALLBACK_FIRST_DIVISION_LEAGUES[2], FALLBACK_FIRST_DIVISION_LEAGUES[0]])
        default_bots = DEFAULT_BOT_TEAM_NAMES[:7]
        default_teams = build_league_teams("Your Club FC", default_bots, "Manager", default_leagues)
        active_league = {
            "id": 0,
            "code": "DEMO",
            "name": "Opening Call-Ups League",
            "creator_username": "Manager",
            "bot_count": 7,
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
        active_league["leagues"] = chosen_leagues
        active_league["eligible_league_ids"] = [lg["id"] for lg in chosen_leagues]
        active_league["teams"] = sync_teams_chosen_leagues(active_league.get("teams") or [], chosen_leagues)

    return active_league, user_leagues


def build_draft_payload(active_league: dict, draft_state: dict, player_pool: list[dict]) -> dict:
    drafted_ids = {pk["player"]["id"] for pk in draft_state["picks"] if pk.get("player")}
    available_players = [p for p in player_pool if p["id"] not in drafted_ids]

    round_1_order = draft_state["round_1_order"]
    total_teams = len(round_1_order)
    total_picks = draft_state["total_rounds"] * total_teams
    curr_idx = draft_state["current_pick_index"]

    if curr_idx < total_picks:
        curr_round, curr_pick_in_round, curr_pick_label, on_clock_team = get_team_for_pick_index(round_1_order, curr_idx)
    else:
        curr_round = draft_state["total_rounds"]
        curr_pick_in_round = total_teams
        curr_pick_label = f"{curr_round}.{curr_pick_in_round:02d}"
        on_clock_team = next((t for t in round_1_order if t.get("is_user")), round_1_order[0])

    if curr_idx + 1 < total_picks:
        _, _, next_pick_label, up_next_team = get_team_for_pick_index(round_1_order, curr_idx + 1)
    else:
        next_pick_label = "Done"
        up_next_team = None

    # Build current round board rows (1 .. total_teams in current round)
    round_start_idx = (curr_round - 1) * total_teams
    picks_by_overall = {pk["overall_pick"]: pk for pk in draft_state["picks"]}
    current_round_board = []
    for offset in range(total_teams):
        p_idx = round_start_idx + offset
        r_num, p_in_r, p_label, tm = get_team_for_pick_index(round_1_order, p_idx)
        completed_pick = picks_by_overall.get(p_idx + 1)
        if completed_pick:
            row_status = "completed"
            status_text = "Locked In"
        elif p_idx == curr_idx and not draft_state["is_complete"]:
            row_status = "active"
            status_text = "On The Clock"
        elif p_idx == curr_idx + 1 and not draft_state["is_complete"]:
            row_status = "next"
            status_text = "Up Next"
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

    return {
        "league": {
            "code": active_league.get("code"),
            "name": active_league.get("name"),
            "user_team_name": active_league.get("user_team_name"),
            "bot_count": active_league.get("bot_count"),
            "total_teams": total_teams,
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
        },
        "current_round_board": current_round_board,
        "all_picks": draft_state["picks"],
        "rosters": draft_state["rosters"],
        "available_players": available_players,
    }
