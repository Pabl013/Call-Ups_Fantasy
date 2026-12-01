import json
import os
import secrets

from flask import request, session

from config import LEAGUES_FILE
from constants import (
    DEFAULT_BOT_TEAM_NAMES,
    FALLBACK_FIRST_DIVISION_LEAGUES,
    ROSTER_SLOTS_TEMPLATE,
)
from extensions import db
from models import League


def load_leagues() -> dict:
    if not os.path.exists(LEAGUES_FILE):
        return {}
    try:
        with open(LEAGUES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def save_leagues(leagues_data: dict) -> None:
    with open(LEAGUES_FILE, "w", encoding="utf-8") as f:
        json.dump(leagues_data, f, indent=2)


def generate_league_code(existing_codes=()) -> str:
    while True:
        code = "".join(secrets.choice("0123456789") for _ in range(6))
        if code not in existing_codes:
            return code


def normalize_chosen_leagues(chosen_leagues: list[dict] | None) -> list[dict]:
    normalized = []
    seen_ids = set()
    for lg in (chosen_leagues or []):
        if not isinstance(lg, dict):
            continue
        lid = str(lg.get("id") or "").strip()
        lname = (lg.get("name") or "").strip()
        lcountry = (lg.get("country") or "").strip()
        if not lid or lid in seen_ids:
            continue
        seen_ids.add(lid)
        normalized.append({
            "id": lid,
            "name": lname or f"League {lid}",
            "country": lcountry or "International",
            "players_pool": lg.get("players_pool") or f"First Division • All {lname or lid} Squads",
        })
    return normalized


def sync_teams_chosen_leagues(teams: list[dict], chosen_leagues: list[dict] | None) -> list[dict]:
    norm_leagues = normalize_chosen_leagues(chosen_leagues)
    league_ids = [lg["id"] for lg in norm_leagues]
    synced = []
    for tm in (teams or []):
        if not isinstance(tm, dict):
            continue
        updated_tm = dict(tm)
        updated_tm["eligible_league_ids"] = list(league_ids)
        updated_tm["eligible_leagues"] = [dict(lg) for lg in norm_leagues]
        synced.append(updated_tm)
    return synced


def build_league_teams(
    user_team_name: str,
    bot_team_names: list[str],
    creator_username: str = "Manager",
    chosen_leagues: list[dict] | None = None,
) -> list[dict]:
    norm_leagues = normalize_chosen_leagues(chosen_leagues)
    league_ids = [lg["id"] for lg in norm_leagues]
    teams = [
        {
            "id": "user",
            "name": user_team_name,
            "is_user": True,
            "manager": f"@{creator_username}",
            "slot": 1,
            "eligible_league_ids": list(league_ids),
            "eligible_leagues": [dict(lg) for lg in norm_leagues],
        }
    ]
    for idx, b_name in enumerate(bot_team_names, start=1):
        teams.append({
            "id": f"bot_{idx}",
            "name": b_name,
            "is_user": False,
            "manager": f"Bot #{idx}",
            "slot": idx + 1,
            "eligible_league_ids": list(league_ids),
            "eligible_leagues": [dict(lg) for lg in norm_leagues],
        })
    return teams


def get_user_leagues(user) -> list[dict]:
    if not user or not getattr(user, "is_authenticated", False):
        return []

    all_leagues = load_leagues()

    # 1. Fetch all leagues for this user from the SQLAlchemy database
    db_leagues = (
        League.query.filter_by(creator_id=user.id)
        .order_by(League.id.desc())
        .all()
    )

    # Collect existing codes from DB leagues
    existing_db_codes = set()
    for dbl in db_leagues:
        if dbl.code:
            existing_db_codes.add(str(dbl.code).strip())
        elif dbl.name and dbl.name.startswith("League #"):
            existing_db_codes.add(dbl.name.replace("League #", "").strip())

    # 2. Backfill any leagues present in leagues.json for this user that aren't in the DB yet
    backfilled = False
    json_updated = False
    for code, data in list(all_leagues.items()):
        if not isinstance(data, dict):
            continue
        if data.get("creator_id") == user.id or data.get("creator_username") == user.username:
            if data.get("creator_id") != user.id:
                data["creator_id"] = user.id
                json_updated = True
            league_code = str(data.get("code") or code)
            if league_code not in existing_db_codes:
                bot_count = int(data.get("bot_count", 7))
                leagues_list = normalize_chosen_leagues(data.get("leagues", []))
                league_name = (data.get("name") or f"League #{league_code}").strip()
                user_team = (data.get("user_team_name") or f"{user.username} FC").strip()
                bot_names = data.get("bot_team_names")
                if not isinstance(bot_names, list) or len(bot_names) != bot_count:
                    bot_names = [DEFAULT_BOT_TEAM_NAMES[(i - 1) % len(DEFAULT_BOT_TEAM_NAMES)] for i in range(1, bot_count + 1)]
                raw_teams = data.get("teams")
                if isinstance(raw_teams, list) and len(raw_teams) == bot_count + 1:
                    teams_list = sync_teams_chosen_leagues(raw_teams, leagues_list)
                else:
                    teams_list = build_league_teams(user_team, bot_names, user.username, leagues_list)
                new_db_league = League(
                    code=league_code,
                    name=league_name,
                    number_of_bots=bot_count,
                    user_team_name=user_team,
                    bot_team_names=bot_names,
                    teams=teams_list,
                    football_leagues=leagues_list,
                    draft_state=data.get("draft_state"),
                    creator_id=user.id,
                )
                db.session.add(new_db_league)
                existing_db_codes.add(league_code)
                backfilled = True

    if backfilled:
        db.session.commit()
        db_leagues = (
            League.query.filter_by(creator_id=user.id)
            .order_by(League.id.desc())
            .all()
        )

    user_leagues = []
    db_updated = False
    for dbl in db_leagues:
        if dbl.code:
            code = str(dbl.code).strip()
        elif dbl.name and dbl.name.startswith("League #"):
            code = dbl.name.replace("League #", "").strip()
            dbl.code = code
            db_updated = True
        else:
            matched_code = next(
                (str(c) for c, d in all_leagues.items() if isinstance(d, dict) and d.get("id") == dbl.id),
                None,
            )
            code = matched_code or str(dbl.id)
            dbl.code = code
            db_updated = True

        json_entry = all_leagues.get(code) if isinstance(all_leagues.get(code), dict) else {}
        bot_count = dbl.number_of_bots or int(json_entry.get("bot_count", 7))
        chosen_leagues = normalize_chosen_leagues(dbl.football_leagues or json_entry.get("leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])

        user_team_name = (
            dbl.user_team_name
            or json_entry.get("user_team_name")
            or f"{user.username} FC"
        )
        bot_team_names = dbl.bot_team_names or json_entry.get("bot_team_names")
        if not isinstance(bot_team_names, list) or len(bot_team_names) != bot_count:
            bot_team_names = [
                DEFAULT_BOT_TEAM_NAMES[(i - 1) % len(DEFAULT_BOT_TEAM_NAMES)]
                for i in range(1, bot_count + 1)
            ]

        raw_teams = dbl.teams or json_entry.get("teams")
        if not isinstance(raw_teams, list) or len(raw_teams) != bot_count + 1:
            teams = build_league_teams(user_team_name, bot_team_names, user.username, chosen_leagues)
        else:
            teams = sync_teams_chosen_leagues(raw_teams, chosen_leagues)

        draft_state = dbl.draft_state or json_entry.get("draft_state")

        if (
            not dbl.user_team_name
            or not dbl.bot_team_names
            or dbl.teams != teams
            or dbl.football_leagues != chosen_leagues
            or (draft_state and not dbl.draft_state)
        ):
            dbl.user_team_name = user_team_name
            dbl.bot_team_names = bot_team_names
            dbl.teams = teams
            dbl.football_leagues = chosen_leagues
            if draft_state and not dbl.draft_state:
                dbl.draft_state = draft_state
            db_updated = True

        config = {
            "id": dbl.id,
            "code": code,
            "name": dbl.name,
            "creator_id": user.id,
            "creator_username": user.username,
            "bot_count": bot_count,
            "user_team_name": user_team_name,
            "bot_team_names": bot_team_names,
            "team_names": [user_team_name, *bot_team_names],
            "teams": teams,
            "leagues": chosen_leagues,
            "eligible_league_ids": [lg["id"] for lg in chosen_leagues],
            "draft_state": draft_state,
        }
        user_leagues.append(config)

        if code not in all_leagues or all_leagues[code] != config:
            all_leagues[code] = config
            json_updated = True

    if db_updated:
        db.session.commit()
    if json_updated:
        save_leagues(all_leagues)

    return user_leagues


def resolve_user_active_league(user) -> tuple[dict | None, list[dict]]:
    user_leagues = get_user_leagues(user)
    requested_code = (request.args.get("league") or session.get("active_league_code") or "").strip()
    active_league = next(
        (lg for lg in user_leagues if str(lg["code"]) == str(requested_code)),
        user_leagues[0] if user_leagues else None,
    )
    if active_league:
        session["active_league_code"] = active_league["code"]
        session["league_config"] = active_league
    return active_league, user_leagues


def build_user_team_view(league: dict | None) -> dict:
    required_by_pos = {"ATT": 3, "MID": 3, "DEF": 4, "GK": 1}
    counts_by_pos = {"ATT": 0, "MID": 0, "DEF": 0, "GK": 0}
    default_slots = [
        {
            "slot": s["slot"],
            "pos_code": s["pos_code"],
            "player": None,
            "round": None,
            "pick_label": None,
            "overall_pick": None,
        }
        for s in ROSTER_SLOTS_TEMPLATE
    ]

    if not isinstance(league, dict):
        return {
            "roster_slots": default_slots,
            "drafted_players": [],
            "drafted_count": 0,
            "total_slots": len(ROSTER_SLOTS_TEMPLATE),
            "total_proj_pts": 0.0,
            "counts_by_pos": counts_by_pos,
            "required_by_pos": required_by_pos,
            "draft_started": False,
            "draft_complete": False,
        }

    draft_state = league.get("draft_state") if isinstance(league.get("draft_state"), dict) else None
    if not draft_state:
        return {
            "roster_slots": default_slots,
            "drafted_players": [],
            "drafted_count": 0,
            "total_slots": len(ROSTER_SLOTS_TEMPLATE),
            "total_proj_pts": 0.0,
            "counts_by_pos": counts_by_pos,
            "required_by_pos": required_by_pos,
            "draft_started": False,
            "draft_complete": False,
        }

    raw_picks = draft_state.get("picks") if isinstance(draft_state.get("picks"), list) else []
    user_picks_by_pid: dict[int | str, dict] = {}
    for pk in raw_picks:
        if not isinstance(pk, dict):
            continue
        if pk.get("is_user") or str(pk.get("team_id")) == "user":
            pl = pk.get("player")
            if isinstance(pl, dict) and pl.get("id") is not None:
                user_picks_by_pid[pl["id"]] = pk

    raw_rosters = draft_state.get("rosters") if isinstance(draft_state.get("rosters"), dict) else {}
    raw_user_roster = raw_rosters.get("user") if isinstance(raw_rosters.get("user"), list) else []

    roster_slots = []
    drafted_players = []
    source_slots = raw_user_roster if len(raw_user_roster) == len(ROSTER_SLOTS_TEMPLATE) else default_slots

    for idx, slot_entry in enumerate(source_slots):
        fallback_def = ROSTER_SLOTS_TEMPLATE[idx]
        slot_name = (slot_entry.get("slot") if isinstance(slot_entry, dict) else None) or fallback_def["slot"]
        pos_code = (slot_entry.get("pos_code") if isinstance(slot_entry, dict) else None) or fallback_def["pos_code"]
        player = slot_entry.get("player") if isinstance(slot_entry, dict) and isinstance(slot_entry.get("player"), dict) else None
        matched_pick = user_picks_by_pid.get(player.get("id")) if player else None
        round_num = (slot_entry.get("round") if isinstance(slot_entry, dict) else None) or (matched_pick.get("round") if matched_pick else None)
        pick_label = (slot_entry.get("pick_label") if isinstance(slot_entry, dict) else None) or (matched_pick.get("pick_label") if matched_pick else None)
        overall_pick = matched_pick.get("overall_pick") if matched_pick else None

        normalized_slot = {
            "slot": slot_name,
            "pos_code": pos_code,
            "player": player,
            "round": round_num,
            "pick_label": pick_label,
            "overall_pick": overall_pick,
        }
        roster_slots.append(normalized_slot)

        if player:
            p_pos = player.get("pos_code") or pos_code
            if p_pos in counts_by_pos:
                counts_by_pos[p_pos] += 1
            drafted_players.append(normalized_slot)

    # Sort drafted_players by overall pick order if available, keeping roster order as tiebreaker
    drafted_players.sort(key=lambda item: (item["overall_pick"] is None, item["overall_pick"] or 9999))
    total_proj_pts = round(
        sum(float((item["player"] or {}).get("proj_pts") or 0.0) for item in drafted_players),
        1,
    )

    return {
        "roster_slots": roster_slots,
        "drafted_players": drafted_players,
        "drafted_count": len(drafted_players),
        "total_slots": len(ROSTER_SLOTS_TEMPLATE),
        "total_proj_pts": total_proj_pts,
        "counts_by_pos": counts_by_pos,
        "required_by_pos": required_by_pos,
        "draft_started": True,
        "draft_complete": bool(draft_state.get("is_complete")),
    }
