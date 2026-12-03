# Manages league teams, rosters, and trades.
import copy
import json
import os
import secrets
import re

from flask import request, session
from sqlalchemy.orm.attributes import flag_modified

from config import LEAGUES_FILE
from constants import (
    BENCH_SLOTS_TEMPLATE,
    CONTRACT_VALUE_RANGE_LABEL,
    CURATED_LEAGUE_PLAYERS,
    DEFAULT_BOT_TEAM_NAMES,
    DEFAULT_TEAM_BUDGET,
    FALLBACK_FIRST_DIVISION_LEAGUES,
    MAX_TEAM_BUDGET_MILLIONS,
    MIN_PLAYER_CONTRACT_VALUE,
    MIN_TEAM_BUDGET_MILLIONS,
    POSITION_CODE_MAP,
    ROSTER_SLOTS_TEMPLATE,
    TAXI_SLOTS_TEMPLATE,
)
from extensions import db
from models import League
from services.contract_service import (
    CONTRACT_VALUATION_VERSION,
    format_contract_value,
    resolve_players_batch_contracts,
)


# Handles format budget millions.
def format_budget_millions(amount: int | float | None) -> str:
    val = float(amount if amount is not None else DEFAULT_TEAM_BUDGET)
    return f"${val / 1_000_000:.1f}M"


# Handles normalize team budget.
def normalize_team_budget(raw_budget) -> int:
    # This runs when the team budget is missing.
    if raw_budget is None:
        return DEFAULT_TEAM_BUDGET
    try:
        val = int(round(float(raw_budget)))
    except (TypeError, ValueError):
        return DEFAULT_TEAM_BUDGET
    # If stored in millions (e.g. 100), scale to dollars
    # This runs when 0 is less than the budget value is at most max team budget millions * 10.
    if 0 < val <= MAX_TEAM_BUDGET_MILLIONS * 10:
        val = val * 1_000_000
    min_dollars = MIN_TEAM_BUDGET_MILLIONS * 1_000_000
    max_dollars = MAX_TEAM_BUDGET_MILLIONS * 1_000_000
    # This runs when the budget value is at most 0.
    if val <= 0:
        return DEFAULT_TEAM_BUDGET
    return max(min_dollars, min(max_dollars, val))


# Handles calculate roster spent budget.
def calculate_roster_spent_budget(team_roster: list[dict] | None) -> int:
    if not isinstance(team_roster, list):
        return 0
    spent = 0
    for slot_entry in team_roster:
        if isinstance(slot_entry, dict) and isinstance(slot_entry.get("player"), dict):
            pl = slot_entry["player"]
            cost = int(pl.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
            spent += cost
    return spent


# Handles normalize pos pair.
def _normalize_pos_pair(raw_pos: str | None) -> tuple[str, str]:
    cleaned = (raw_pos or "").strip()
    # This runs when the normalized value.upper() is included in {'att', 'mid', 'def', 'gk'}.
    if cleaned.upper() in {"ATT", "MID", "DEF", "GK"}:
        code = cleaned.upper()
        full_map = {"ATT": "Attacker", "MID": "Midfielder", "DEF": "Defender", "GK": "Goalkeeper"}
        return full_map[code], code
    lower = cleaned.lower()
    for key, val in POSITION_CODE_MAP.items():
        if key in lower:
            return val
    return ("Midfielder", "MID")


# Handles load leagues.
def load_leagues() -> dict:
    if not os.path.exists(LEAGUES_FILE):
        return {}
    try:
        with open(LEAGUES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


# Handles save leagues.
def save_leagues(leagues_data: dict) -> None:
    with open(LEAGUES_FILE, "w", encoding="utf-8") as f:
        json.dump(leagues_data, f, indent=2)


# Handles generate league code.
def generate_league_code(existing_codes=()) -> str:
    while True:
        code = "".join(secrets.choice("0123456789") for _ in range(6))
        if code not in existing_codes:
            return code


# Handles normalize chosen leagues.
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


# Handles calculate squad spent budget.
def calculate_squad_spent_budget(draft_state: dict | None, team_id: str, rosters: dict[str, list[dict]] | None = None) -> int:
    resolved_rosters = rosters if isinstance(rosters, dict) else (
        draft_state.get("rosters") if isinstance(draft_state, dict) and isinstance(draft_state.get("rosters"), dict) else {}
    )
    spent = calculate_roster_spent_budget(resolved_rosters.get(team_id))
    # This runs when the draft state has the expected dict format.
    if isinstance(draft_state, dict):
        bench_map = draft_state.get("bench_rosters")
        # This runs when bench map has the expected dict format.
        if isinstance(bench_map, dict):
            spent += calculate_roster_spent_budget(bench_map.get(team_id))
        taxi_map = draft_state.get("taxi_rosters")
        # This runs when taxi map has the expected dict format.
        if isinstance(taxi_map, dict):
            spent += calculate_roster_spent_budget(taxi_map.get(team_id))
    return spent


# Handles sync teams chosen leagues.
def sync_teams_chosen_leagues(
    teams: list[dict],
    chosen_leagues: list[dict] | None,
    team_budget: int | None = None,
    rosters: dict[str, list[dict]] | None = None,
    draft_state: dict | None = None,
) -> list[dict]:
    norm_leagues = normalize_chosen_leagues(chosen_leagues)
    league_ids = [lg["id"] for lg in norm_leagues]
    resolved_league_budget = normalize_team_budget(team_budget) if team_budget is not None else None
    synced = []
    for tm in (teams or []):
        if not isinstance(tm, dict):
          continue

        updated_tm = dict(tm)
        tid = str(updated_tm.get("id") or "")

        # Set the default logo color for existing user teams
        # This runs when tid equals 'user'.
        if tid == "user":
            updated_tm.setdefault("logo_color", "#2997ff")

        updated_tm["eligible_league_ids"] = list(league_ids)
        updated_tm["eligible_leagues"] = [dict(lg) for lg in norm_leagues]

        max_b = resolved_league_budget if resolved_league_budget is not None else normalize_team_budget(updated_tm.get("max_budget"))
        # This runs when the draft state has the expected dict format or (rosters has the expected dict format and tid is included in rosters).
        if isinstance(draft_state, dict) or (isinstance(rosters, dict) and tid in rosters):
            spent_b = calculate_squad_spent_budget(draft_state, tid, rosters=rosters)
        else:
            spent_b = int(updated_tm.get("spent_budget") or 0)
        rem_b = max(0, max_b - spent_b)

        updated_tm["max_budget"] = max_b
        updated_tm["spent_budget"] = spent_b
        updated_tm["remaining_budget"] = rem_b
        updated_tm["max_budget_label"] = format_budget_millions(max_b)
        updated_tm["spent_budget_label"] = format_budget_millions(spent_b)
        updated_tm["remaining_budget_label"] = format_budget_millions(rem_b)
        synced.append(updated_tm)
    return synced


# Handles build league teams.
def build_league_teams(
    user_team_name: str,
    bot_team_names: list[str],
    creator_username: str = "Manager",
    chosen_leagues: list[dict] | None = None,
    team_budget: int = DEFAULT_TEAM_BUDGET,
) -> list[dict]:
    norm_leagues = normalize_chosen_leagues(chosen_leagues)
    league_ids = [lg["id"] for lg in norm_leagues]
    max_b = normalize_team_budget(team_budget)
    max_label = format_budget_millions(max_b)
    zero_label = format_budget_millions(0)

    teams = [
        {
           "id": "user",
           "name": user_team_name,
           "logo_color": "#2997ff",
           "is_user": True,
            "manager": f"@{creator_username}",
            "slot": 1,
            "eligible_league_ids": list(league_ids),
            "eligible_leagues": [dict(lg) for lg in norm_leagues],
            "max_budget": max_b,
            "spent_budget": 0,
            "remaining_budget": max_b,
            "max_budget_label": max_label,
            "spent_budget_label": zero_label,
            "remaining_budget_label": max_label,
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
            "max_budget": max_b,
            "spent_budget": 0,
            "remaining_budget": max_b,
            "max_budget_label": max_label,
            "spent_budget_label": zero_label,
            "remaining_budget_label": max_label,
        })
    return teams


# Handles upgrade draft state contracts.
def upgrade_draft_state_contracts(
    draft_state: dict,
    chosen_leagues: list[dict] | None,
    total_teams: int = 8,
) -> bool:
    """Recompute player contract valuations across an existing draft_state (rosters, bench, taxi, picks, signings)."""
    if not isinstance(draft_state, dict):
        return False
    # This runs when the draft state.get('contract valuation version') equals contract valuation version.
    if draft_state.get("contract_valuation_version") == CONTRACT_VALUATION_VERSION:
        return False

    from services.football_api import get_draft_pool_for_chosen_leagues

    norm_leagues = normalize_chosen_leagues(chosen_leagues or draft_state.get("chosen_leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])
    league_ids = [str(lg["id"]) for lg in norm_leagues]
    pool = get_draft_pool_for_chosen_leagues(norm_leagues, total_teams=max(2, total_teams))
    value_by_pid: dict[str, int] = {
        str(p["id"]): int(p["contract_value"])
        for p in pool
        if isinstance(p, dict) and p.get("id") is not None and p.get("contract_value") is not None
    }

    import unicodedata

    # Handles strip accents.
    def _strip_accents(s: str) -> str:
        return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii").lower().strip()

    # Handles name sig.
    def _name_sig(name: str) -> tuple[str, str]:
        cleaned = _strip_accents(name).replace(".", " ")
        parts = [tok for tok in cleaned.split() if tok]
        if not parts:
            return ("", "")
        # This runs when the number of parts equals 1.
        if len(parts) == 1:
            return ("", parts[0])
        return (parts[0][0], parts[-1])

    pool_by_sig: dict[tuple[str, str, str], int] = {}
    for p in pool:
        # This runs when a the player record has the expected dict format and a the player record.get('name') and (a the player record.get('contract value') is available).
        if isinstance(p, dict) and p.get("name") and p.get("contract_value") is not None:
            f_init, surname = _name_sig(str(p["name"]))
            sig_key = (str(p.get("league_id") or ""), f_init, surname)
            if surname and sig_key not in pool_by_sig:
                pool_by_sig[sig_key] = int(p["contract_value"])

    extra_players: dict[str, dict] = {}

    # Handles collect missing.
    def _collect_missing(pl: dict | None) -> None:
        # This runs when pl has the expected dict format and pl.get('id') is available.
        if isinstance(pl, dict) and pl.get("id") is not None:
            pid_s = str(pl["id"])
            # This runs when pid s is included in value by pid.
            if pid_s in value_by_pid:
                return
            f_init, surname = _name_sig(str(pl.get("name") or ""))
            sig_key = (str(pl.get("league_id") or ""), f_init, surname)
            # This runs when surname and sig key is included in pool by sig.
            if surname and sig_key in pool_by_sig:
                value_by_pid[pid_s] = pool_by_sig[sig_key]
                return
            if pid_s not in extra_players:
                pl_copy = dict(pl)
                try:
                    # This runs when int(pl copy['id']) is at least 1000000.
                    if int(pl_copy["id"]) >= 1_000_000:
                        pl_copy["is_synthetic"] = True
                except (TypeError, ValueError):
                    pass
                extra_players[pid_s] = pl_copy

    for bucket_name in ("rosters", "bench_rosters", "taxi_rosters"):
        bucket = draft_state.get(bucket_name)
        # This runs when bucket has the expected dict format.
        if isinstance(bucket, dict):
            for slots in bucket.values():
                # This runs when slots has the expected list format.
                if isinstance(slots, list):
                    for s_entry in slots:
                        # This runs when s entry has the expected dict format.
                        if isinstance(s_entry, dict):
                            _collect_missing(s_entry.get("player"))

    for pk in (draft_state.get("picks") or []):
        # This runs when a draft pick has the expected dict format.
        if isinstance(pk, dict):
            _collect_missing(pk.get("player"))

    for sg in (draft_state.get("post_draft_signings") or []):
        # This runs when a squad selection has the expected dict format.
        if isinstance(sg, dict):
            _collect_missing(sg.get("player"))

    # This runs when extra players.
    if extra_players:
        resolved_extras = resolve_players_batch_contracts(
            list(extra_players.values()),
            league_ids=league_ids,
            max_network_lookups=2,
        )
        for rp in resolved_extras:
            # This runs when rp.get('id') is available.
            if rp.get("id") is not None:
                value_by_pid[str(rp["id"])] = int(rp["contract_value"])

    # Handles apply to player.
    def _apply_to_player(pl: dict | None) -> int | None:
        # This runs when not isinstance(pl, dict) or pl.get('id') is missing.
        if not isinstance(pl, dict) or pl.get("id") is None:
            return None
        v_i = int(value_by_pid.get(str(pl["id"]), MIN_PLAYER_CONTRACT_VALUE))
        pl["contract_value"] = v_i
        pl["contract_label"] = format_contract_value(v_i)
        return v_i

    for bucket_name in ("rosters", "bench_rosters", "taxi_rosters"):
        bucket = draft_state.get(bucket_name)
        # This runs when bucket has the expected dict format.
        if isinstance(bucket, dict):
            for slots in bucket.values():
                # This runs when slots has the expected list format.
                if isinstance(slots, list):
                    for s_entry in slots:
                        if isinstance(s_entry, dict) and isinstance(s_entry.get("player"), dict):
                            _apply_to_player(s_entry["player"])

    for pk in (draft_state.get("picks") or []):
        if isinstance(pk, dict) and not pk.get("passed") and isinstance(pk.get("player"), dict):
            v_i = _apply_to_player(pk["player"])
            # This runs when v i is available.
            if v_i is not None:
                pk["contract_value"] = v_i
                pk["contract_label"] = format_contract_value(v_i)

    for sg in (draft_state.get("post_draft_signings") or []):
        if isinstance(sg, dict) and isinstance(sg.get("player"), dict):
            v_i = _apply_to_player(sg["player"])
            # This runs when v i is available.
            if v_i is not None:
                sg["contract_value"] = v_i
                sg["contract_label"] = format_contract_value(v_i)

    draft_state["contract_valuation_version"] = CONTRACT_VALUATION_VERSION
    return True


# Handles get user leagues.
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
        # This runs when dbl.code.
        if dbl.code:
            existing_db_codes.add(str(dbl.code).strip())
        # This runs when dbl.name and dbl.name.startswith('league #').
        elif dbl.name and dbl.name.startswith("League #"):
            existing_db_codes.add(dbl.name.replace("League #", "").strip())

    # 2. Backfill any leagues present in leagues.json for this user that aren't in the DB yet
    backfilled = False
    json_updated = False
    for code, data in list(all_leagues.items()):
        if not isinstance(data, dict):
            continue
        # This runs when data.get('creator id') equals user.id or data.get('creator username') equals user.username.
        if data.get("creator_id") == user.id or data.get("creator_username") == user.username:
            if data.get("creator_id") != user.id:
                data["creator_id"] = user.id
                json_updated = True
            league_code = str(data.get("code") or code)
            if league_code not in existing_db_codes:
                bot_count = int(data.get("bot_count", 7))
                team_budget = normalize_team_budget(data.get("team_budget"))
                leagues_list = normalize_chosen_leagues(data.get("leagues", []))
                league_name = (data.get("name") or f"League #{league_code}").strip()
                user_team = (data.get("user_team_name") or f"{user.username} FC").strip()
                bot_names = data.get("bot_team_names")
                if not isinstance(bot_names, list) or len(bot_names) != bot_count:
                    bot_names = [DEFAULT_BOT_TEAM_NAMES[(i - 1) % len(DEFAULT_BOT_TEAM_NAMES)] for i in range(1, bot_count + 1)]
                draft_state_val = data.get("draft_state")
                rosters_map = draft_state_val.get("rosters") if isinstance(draft_state_val, dict) else None
                raw_teams = data.get("teams")
                # This runs when raw teams has the expected list format and the number of raw teams equals bot count + 1.
                if isinstance(raw_teams, list) and len(raw_teams) == bot_count + 1:
                    teams_list = sync_teams_chosen_leagues(raw_teams, leagues_list, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state_val)
                else:
                    teams_list = build_league_teams(user_team, bot_names, user.username, leagues_list, team_budget=team_budget)
                    # This runs when rosters map.
                    if rosters_map:
                        teams_list = sync_teams_chosen_leagues(teams_list, leagues_list, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state_val)
                new_db_league = League(
                    code=league_code,
                    name=league_name,
                    number_of_bots=bot_count,
                    team_budget=team_budget,
                    user_team_name=user_team,
                    bot_team_names=bot_names,
                    teams=teams_list,
                    football_leagues=leagues_list,
                    draft_state=draft_state_val,
                    creator_id=user.id,
                )
                db.session.add(new_db_league)
                existing_db_codes.add(league_code)
                backfilled = True

    # This runs when backfilled.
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
        # This runs when dbl.code.
        if dbl.code:
            code = str(dbl.code).strip()
        # This runs when dbl.name and dbl.name.startswith('league #').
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
        team_budget = normalize_team_budget(dbl.team_budget or json_entry.get("team_budget"))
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

        # Handles ds progress key.
        def _ds_progress_key(ds_obj: dict) -> tuple[int, int, int, int]:
            locks_root = ds_obj.get("weekly_locks") if isinstance(ds_obj.get("weekly_locks"), dict) else {}
            lock_total = sum(
                len(t_map)
                for wk_map in locks_root.values() if isinstance(wk_map, dict)
                for t_map in wk_map.values() if isinstance(t_map, dict)
            )
            return (
                int(ds_obj.get("current_pick_index") or 0),
                len(ds_obj.get("post_draft_signings") or []),
                len(ds_obj.get("trades") or []),
                lock_total,
            )

        db_ds = dbl.draft_state if isinstance(dbl.draft_state, dict) else None
        json_ds = json_entry.get("draft_state") if isinstance(json_entry.get("draft_state"), dict) else None
        # This runs when db ds and json ds.
        if db_ds and json_ds:
            draft_state = copy.deepcopy(json_ds if _ds_progress_key(json_ds) > _ds_progress_key(db_ds) else db_ds)
        else:
            draft_state = copy.deepcopy(db_ds or json_ds)

        if isinstance(draft_state, dict) and draft_state.get("contract_valuation_version") != CONTRACT_VALUATION_VERSION:
            # This runs when upgrade draft state contracts(the draft state, chosen leagues, total teams=bot count + 1).
            if upgrade_draft_state_contracts(draft_state, chosen_leagues, total_teams=bot_count + 1):
                db_updated = True
                json_updated = True

        rosters_map = draft_state.get("rosters") if isinstance(draft_state, dict) else None

        raw_teams = dbl.teams or json_entry.get("teams")
        if not isinstance(raw_teams, list) or len(raw_teams) != bot_count + 1:
            teams = build_league_teams(user_team_name, bot_team_names, user.username, chosen_leagues, team_budget=team_budget)
            # This runs when rosters map.
            if rosters_map:
                teams = sync_teams_chosen_leagues(teams, chosen_leagues, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state)
        else:
            teams = sync_teams_chosen_leagues(raw_teams, chosen_leagues, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state)

        # This runs when the draft state has the expected dict format and the draft state.get('round 1 order') has the expected list format.
        if isinstance(draft_state, dict) and isinstance(draft_state.get("round_1_order"), list):
            draft_state["round_1_order"] = sync_teams_chosen_leagues(
                draft_state["round_1_order"],
                chosen_leagues,
                team_budget=team_budget,
                rosters=rosters_map,
                draft_state=draft_state,
            )

        if (
            not dbl.user_team_name
            or not dbl.bot_team_names
            or dbl.team_budget != team_budget
            or dbl.teams != teams
            or dbl.football_leagues != chosen_leagues
            or dbl.draft_state != draft_state
        ):
            dbl.user_team_name = user_team_name
            dbl.bot_team_names = bot_team_names
            dbl.team_budget = team_budget
            dbl.teams = teams
            dbl.football_leagues = chosen_leagues
            flag_modified(dbl, "bot_team_names")
            flag_modified(dbl, "teams")
            flag_modified(dbl, "football_leagues")
            if draft_state is not None and dbl.draft_state != draft_state:
                dbl.draft_state = copy.deepcopy(draft_state)
                flag_modified(dbl, "draft_state")
            db_updated = True

        config = {
            "id": dbl.id,
            "code": code,
            "name": dbl.name,
            "creator_id": user.id,
            "creator_username": user.username,
            "bot_count": bot_count,
            "team_budget": team_budget,
            "team_budget_millions": int(round(team_budget / 1_000_000)),
            "team_budget_label": format_budget_millions(team_budget),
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

    # This runs when db updated.
    if db_updated:
        db.session.commit()
    # This runs when json updated.
    if json_updated:
        save_leagues(all_leagues)

    return user_leagues


# Handles resolve user active league.
def resolve_user_active_league(user) -> tuple[dict | None, list[dict]]:
    user_leagues = get_user_leagues(user)
    requested_code = (request.args.get("league") or session.get("active_league_code") or "").strip()
    active_league = next(
        (lg for lg in user_leagues if str(lg["code"]) == str(requested_code)),
        user_leagues[0] if user_leagues else None,
    )
    # This runs when an active league is selected.
    if active_league:
        session["active_league_code"] = active_league["code"]
    session.pop("league_config", None)
    return active_league, user_leagues


# Handles build default slots.
def _build_default_slots(template: list[dict]) -> list[dict]:
    return [
        {
            "slot": s["slot"],
            "pos_code": s["pos_code"],
            "player": None,
            "round": None,
            "pick_label": None,
            "overall_pick": None,
            "acquired_via": None,
        }
        for s in template
    ]


# Handles normalize slot list.
def _normalize_slot_list(raw_slots, template: list[dict], user_picks_by_pid: dict | None = None) -> list[dict]:
    defaults = _build_default_slots(template)
    source = raw_slots if isinstance(raw_slots, list) and len(raw_slots) == len(template) else defaults
    normalized = []
    for idx, slot_entry in enumerate(source):
        fallback_def = template[idx]
        slot_name = (slot_entry.get("slot") if isinstance(slot_entry, dict) else None) or fallback_def["slot"]
        pos_code = (slot_entry.get("pos_code") if isinstance(slot_entry, dict) else None) or fallback_def["pos_code"]
        raw_player = slot_entry.get("player") if isinstance(slot_entry, dict) and isinstance(slot_entry.get("player"), dict) else None
        player = None
        if raw_player:
            player = dict(raw_player)
            player["contract_value"] = int(player.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
            player["contract_label"] = player.get("contract_label") or format_contract_value(player["contract_value"])

        matched_pick = (user_picks_by_pid or {}).get(player.get("id")) if player else None
        round_num = (slot_entry.get("round") if isinstance(slot_entry, dict) else None) or (matched_pick.get("round") if matched_pick else None)
        pick_label = (slot_entry.get("pick_label") if isinstance(slot_entry, dict) else None) or (matched_pick.get("pick_label") if matched_pick else None)
        overall_pick = matched_pick.get("overall_pick") if matched_pick else None
        acquired_via = (slot_entry.get("acquired_via") if isinstance(slot_entry, dict) else None) or ("draft" if matched_pick else None)

        normalized.append({
            "slot": slot_name,
            "pos_code": pos_code,
            "player": player,
            "round": round_num,
            "pick_label": pick_label,
            "overall_pick": overall_pick,
            "acquired_via": acquired_via,
        })
    return normalized


# Handles build user team view.
def build_user_team_view(league: dict | None) -> dict:
    required_by_pos = {"ATT": 3, "MID": 3, "DEF": 4, "GK": 1}
    counts_by_pos = {"ATT": 0, "MID": 0, "DEF": 0, "GK": 0}
    default_slots = _build_default_slots(ROSTER_SLOTS_TEMPLATE)
    default_bench_slots = _build_default_slots(BENCH_SLOTS_TEMPLATE)
    default_taxi_slots = _build_default_slots(TAXI_SLOTS_TEMPLATE)
    total_starting_slots = len(ROSTER_SLOTS_TEMPLATE)
    bench_limit = len(BENCH_SLOTS_TEMPLATE)
    taxi_limit = len(TAXI_SLOTS_TEMPLATE)
    total_squad_slots = total_starting_slots + bench_limit + taxi_limit

    max_budget = normalize_team_budget(league.get("team_budget") if isinstance(league, dict) else DEFAULT_TEAM_BUDGET)
    if isinstance(league, dict) and isinstance(league.get("teams"), list):
        user_tm = next((t for t in league["teams"] if isinstance(t, dict) and t.get("is_user")), None)
        # This runs when user tm and user tm.get('max budget').
        if user_tm and user_tm.get("max_budget"):
            max_budget = normalize_team_budget(user_tm.get("max_budget"))

    # Handles empty view.
    def _empty_view() -> dict:
        return {
            "roster_slots": default_slots,
            "bench_slots": default_bench_slots,
            "taxi_slots": default_taxi_slots,
            "drafted_players": [],
            "bench_players": [],
            "taxi_players": [],
            "drafted_count": 0,
            "total_slots": total_starting_slots,
            "bench_count": 0,
            "bench_limit": bench_limit,
            "open_bench_slots": bench_limit,
            "taxi_count": 0,
            "taxi_limit": taxi_limit,
            "open_taxi_slots": taxi_limit,
            "signed_squad_count": 0,
            "total_squad_slots": total_squad_slots,
            "total_proj_pts": 0.0,
            "bench_proj_pts": 0.0,
            "taxi_proj_pts": 0.0,
            "counts_by_pos": counts_by_pos,
            "required_by_pos": required_by_pos,
            "open_positions": ["ATT", "MID", "DEF", "GK"],
            "draft_started": False,
            "draft_complete": False,
            "max_budget": max_budget,
            "spent_budget": 0,
            "remaining_budget": max_budget,
            "max_budget_label": format_budget_millions(max_budget),
            "spent_budget_label": format_budget_millions(0),
            "remaining_budget_label": format_budget_millions(max_budget),
            "min_contract_value": MIN_PLAYER_CONTRACT_VALUE,
            "contract_range_label": CONTRACT_VALUE_RANGE_LABEL,
            "placeholder_contract_value": MIN_PLAYER_CONTRACT_VALUE,
            "placeholder_contract_label": CONTRACT_VALUE_RANGE_LABEL,
            "user_player_ids": [],
            "league_taken_players": {},
        }

    if not isinstance(league, dict):
        return _empty_view()

    draft_state = league.get("draft_state") if isinstance(league.get("draft_state"), dict) else None
    if not draft_state:
        return _empty_view()

    raw_picks = draft_state.get("picks") if isinstance(draft_state.get("picks"), list) else []
    user_picks_by_pid: dict[int | str, dict] = {}
    for pk in raw_picks:
        if not isinstance(pk, dict):
            continue
        # This runs when a draft pick.get('is user') or str(a draft pick.get('team id')) equals 'user'.
        if pk.get("is_user") or str(pk.get("team_id")) == "user":
            pl = pk.get("player")
            # This runs when pl has the expected dict format and pl.get('id') is available.
            if isinstance(pl, dict) and pl.get("id") is not None:
                user_picks_by_pid[pl["id"]] = pk

    raw_rosters = draft_state.get("rosters") if isinstance(draft_state.get("rosters"), dict) else {}
    raw_bench_rosters = draft_state.get("bench_rosters") if isinstance(draft_state.get("bench_rosters"), dict) else {}
    raw_taxi_rosters = draft_state.get("taxi_rosters") if isinstance(draft_state.get("taxi_rosters"), dict) else {}

    # Map all players currently signed across every club in this league (Starting XI + Bench + Taxi)
    team_name_by_id = {
        str(tm.get("id")): str(tm.get("name") or tm.get("id"))
        for tm in (league.get("teams") or [])
        if isinstance(tm, dict)
    }
    league_taken_players: dict[str, dict] = {}
    for roster_bucket in (raw_rosters, raw_bench_rosters, raw_taxi_rosters):
        for tid, t_slots in roster_bucket.items():
            if not isinstance(t_slots, list):
                continue
            for s_item in t_slots:
                if isinstance(s_item, dict) and isinstance(s_item.get("player"), dict):
                    pl_obj = s_item["player"]
                    # This runs when pl obj.get('id') is available.
                    if pl_obj.get("id") is not None:
                        league_taken_players[str(pl_obj["id"])] = {
                            "team_id": str(tid),
                            "team_name": team_name_by_id.get(str(tid), str(tid)),
                            "is_user": str(tid) == "user",
                        }

    roster_slots = _normalize_slot_list(raw_rosters.get("user"), ROSTER_SLOTS_TEMPLATE, user_picks_by_pid)
    bench_slots = _normalize_slot_list(raw_bench_rosters.get("user"), BENCH_SLOTS_TEMPLATE)
    taxi_slots = _normalize_slot_list(raw_taxi_rosters.get("user"), TAXI_SLOTS_TEMPLATE)

    drafted_players = []
    bench_players = []
    taxi_players = []
    user_player_ids = []

    for slot in roster_slots:
        pl = slot["player"]
        # This runs when pl.
        if pl:
            # This runs when pl.get('id') is available.
            if pl.get("id") is not None:
                user_player_ids.append(pl["id"])
            p_pos = pl.get("pos_code") or slot["pos_code"]
            # This runs when p pos is included in counts by pos.
            if p_pos in counts_by_pos:
                counts_by_pos[p_pos] += 1
            drafted_players.append(slot)

    for slot in bench_slots:
        pl = slot["player"]
        # This runs when pl.
        if pl:
            # This runs when pl.get('id') is available.
            if pl.get("id") is not None:
                user_player_ids.append(pl["id"])
            bench_players.append(slot)

    for slot in taxi_slots:
        pl = slot["player"]
        # This runs when pl.
        if pl:
            # This runs when pl.get('id') is available.
            if pl.get("id") is not None:
                user_player_ids.append(pl["id"])
            taxi_players.append(slot)

    drafted_players.sort(key=lambda item: (item["overall_pick"] is None, item["overall_pick"] or 9999))
    total_proj_pts = round(
        sum(float((item["player"] or {}).get("proj_pts") or 0.0) for item in drafted_players),
        1,
    )
    bench_proj_pts = round(
        sum(float((item["player"] or {}).get("proj_pts") or 0.0) for item in bench_players),
        1,
    )
    taxi_proj_pts = round(
        sum(float((item["player"] or {}).get("proj_pts") or 0.0) for item in taxi_players),
        1,
    )
    all_signed = [*drafted_players, *bench_players, *taxi_players]
    spent_budget = sum(
        int((item["player"] or {}).get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
        for item in all_signed
    )
    remaining_budget = max(0, max_budget - spent_budget)
    open_positions = [
        pos for pos in ("ATT", "MID", "DEF", "GK")
        if any(s["pos_code"] == pos and s["player"] is None for s in roster_slots)
    ]

    return {
        "roster_slots": roster_slots,
        "bench_slots": bench_slots,
        "taxi_slots": taxi_slots,
        "drafted_players": drafted_players,
        "bench_players": bench_players,
        "taxi_players": taxi_players,
        "drafted_count": len(drafted_players),
        "total_slots": total_starting_slots,
        "bench_count": len(bench_players),
        "bench_limit": bench_limit,
        "open_bench_slots": max(0, bench_limit - len(bench_players)),
        "taxi_count": len(taxi_players),
        "taxi_limit": taxi_limit,
        "open_taxi_slots": max(0, taxi_limit - len(taxi_players)),
        "signed_squad_count": len(all_signed),
        "total_squad_slots": total_squad_slots,
        "total_proj_pts": total_proj_pts,
        "bench_proj_pts": bench_proj_pts,
        "taxi_proj_pts": taxi_proj_pts,
        "counts_by_pos": counts_by_pos,
        "required_by_pos": required_by_pos,
        "open_positions": open_positions,
        "draft_started": True,
        "draft_complete": bool(draft_state.get("is_complete")),
        "max_budget": max_budget,
        "spent_budget": spent_budget,
        "remaining_budget": remaining_budget,
        "max_budget_label": format_budget_millions(max_budget),
        "spent_budget_label": format_budget_millions(spent_budget),
        "remaining_budget_label": format_budget_millions(remaining_budget),
        "min_contract_value": MIN_PLAYER_CONTRACT_VALUE,
        "contract_range_label": CONTRACT_VALUE_RANGE_LABEL,
        "placeholder_contract_value": MIN_PLAYER_CONTRACT_VALUE,
        "placeholder_contract_label": CONTRACT_VALUE_RANGE_LABEL,
        "user_player_ids": user_player_ids,
        "league_taken_players": league_taken_players,
    }


# Handles build trade teams payload.
def build_trade_teams_payload(league: dict | None) -> list[dict]:
    """Return all teams in the league along with each team's signed players (Starting XI, Bench, and Taxi)."""
    if not isinstance(league, dict):
        return []

    draft_state = league.get("draft_state") if isinstance(league.get("draft_state"), dict) else {}
    raw_rosters = draft_state.get("rosters") if isinstance(draft_state.get("rosters"), dict) else {}
    raw_bench = draft_state.get("bench_rosters") if isinstance(draft_state.get("bench_rosters"), dict) else {}
    raw_taxi = draft_state.get("taxi_rosters") if isinstance(draft_state.get("taxi_rosters"), dict) else {}

    teams_payload: list[dict] = []
    for tm in (league.get("teams") or []):
        if not isinstance(tm, dict):
            continue
        tid = str(tm.get("id") or "").strip()
        if not tid:
            continue

        seen_pids: set[str] = set()
        team_players: list[dict] = []
        for bucket in (raw_rosters, raw_bench, raw_taxi):
            slots = bucket.get(tid)
            if not isinstance(slots, list):
                continue
            for slot_entry in slots:
                if not isinstance(slot_entry, dict) or not isinstance(slot_entry.get("player"), dict):
                    continue
                pl = slot_entry["player"]
                pid = pl.get("id")
                pid_key = str(pid) if pid is not None else ""
                # This runs when pid key and pid key is included in seen pids.
                if pid_key and pid_key in seen_pids:
                    continue
                # This runs when pid key.
                if pid_key:
                    seen_pids.add(pid_key)

                pos_full, pos_code = _normalize_pos_pair(
                    pl.get("pos_code") or pl.get("position") or slot_entry.get("pos_code")
                )
                c_val = int(pl.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
                c_label = pl.get("contract_label") or format_contract_value(c_val)

                team_players.append({
                    "id": pid,
                    "name": pl.get("name") or "Unknown Player",
                    "role": pl.get("role") or pos_full,
                    "position": pl.get("position") or pos_full,
                    "pos_code": pos_code,
                    "nationality": pl.get("nationality") or "—",
                    "photo": pl.get("photo") or "",
                    "league_label": pl.get("league_label") or pl.get("league_name") or "",
                    "proj_pts": round(float(pl.get("proj_pts") or 0.0), 1),
                    "contract_value": c_val,
                    "contract_label": c_label,
                    "slot": slot_entry.get("slot") or pos_code,
                })

        max_b = normalize_team_budget(tm.get("max_budget") or league.get("team_budget"))
        spent_b = (
            sum(int(p["contract_value"]) for p in team_players)
            if team_players
            else int(tm.get("spent_budget") or 0)
        )
        rem_b = max(0, max_b - spent_b)

        teams_payload.append({
            "id": tid,
            "name": tm.get("name") or tid,
            "is_user": bool(tm.get("is_user") or tid == "user"),
            "manager": tm.get("manager") or ("You" if tm.get("is_user") else "AI Bot"),
            "max_budget": max_b,
            "spent_budget": spent_b,
            "remaining_budget": rem_b,
            "max_budget_label": format_budget_millions(max_b),
            "spent_budget_label": format_budget_millions(spent_b),
            "remaining_budget_label": format_budget_millions(rem_b),
            "players": team_players,
            "player_count": len(team_players),
        })

    return teams_payload


# Handles ensure reserve slots.
def _ensure_reserve_slots(rosters_bucket: dict, team_id: str, template: list[dict]) -> list[dict]:
    existing = rosters_bucket.get(team_id)
    # This runs when existing has the expected list format and the number of existing equals the number of template.
    if isinstance(existing, list) and len(existing) == len(template):
        return existing
    fresh = [
        {"slot": s["slot"], "pos_code": s["pos_code"], "player": None, "round": None, "pick_label": None, "acquired_via": None}
        for s in template
    ]
    rosters_bucket[team_id] = fresh
    return fresh


# Handles build post trade squad.
def _build_post_trade_squad(
    team_xi: list[dict],
    team_bench: list[dict],
    team_taxi: list[dict],
    outgoing_ids: set[str],
    incoming_players: list[dict],
) -> tuple[list[dict], list[dict], list[dict]] | None:
    """Apply outgoing removals and position-valid incoming placements across Starting XI, Bench, and Taxi Squad."""
    xi_slots = copy.deepcopy(team_xi)
    bench_slots = copy.deepcopy(team_bench)
    taxi_slots = copy.deepcopy(team_taxi)

    for bucket in (xi_slots, bench_slots, taxi_slots):
        for slot in bucket:
            if not isinstance(slot, dict) or not isinstance(slot.get("player"), dict):
                continue
            if str(slot["player"].get("id")) in outgoing_ids:
                slot["player"] = None
                slot["round"] = None
                slot["pick_label"] = None
                slot["overall_pick"] = None
                slot["acquired_via"] = None

    # Handles promote reserve to open xi.
    def _promote_reserve_to_open_xi() -> bool:
        for xi_slot in xi_slots:
            if not isinstance(xi_slot, dict) or xi_slot.get("player") is not None:
                continue
            needed_pos = xi_slot.get("pos_code")
            for res_bucket in (bench_slots, taxi_slots):
                for res_slot in res_bucket:
                    res_pl = res_slot.get("player") if isinstance(res_slot, dict) else None
                    if not isinstance(res_pl, dict):
                        continue
                    _, res_pos = _normalize_pos_pair(res_pl.get("pos_code") or res_pl.get("position"))
                    # This runs when res pos equals needed pos.
                    if res_pos == needed_pos:
                        xi_slot["player"] = res_pl
                        xi_slot["round"] = res_slot.get("round")
                        xi_slot["pick_label"] = res_slot.get("pick_label")
                        xi_slot["overall_pick"] = res_slot.get("overall_pick")
                        xi_slot["acquired_via"] = res_slot.get("acquired_via")
                        res_slot["player"] = None
                        res_slot["round"] = None
                        res_slot["pick_label"] = None
                        res_slot["overall_pick"] = None
                        res_slot["acquired_via"] = None
                        return True
        return False

    for raw_pl in incoming_players:
        pl_copy = copy.deepcopy(raw_pl)
        pos_full, pos_code = _normalize_pos_pair(pl_copy.get("pos_code") or pl_copy.get("position"))
        pl_copy["pos_code"] = pos_code
        pl_copy["position"] = pl_copy.get("position") or pos_full
        c_val = int(pl_copy.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
        pl_copy["contract_value"] = c_val
        pl_copy["contract_label"] = pl_copy.get("contract_label") or format_contract_value(c_val)

        target_slot = next(
            (s for s in xi_slots if isinstance(s, dict) and s.get("pos_code") == pos_code and s.get("player") is None),
            None,
        )
        # This runs when target slot is missing.
        if target_slot is None:
            target_slot = next((s for s in bench_slots if isinstance(s, dict) and s.get("player") is None), None)
        # This runs when target slot is missing.
        if target_slot is None:
            target_slot = next((s for s in taxi_slots if isinstance(s, dict) and s.get("player") is None), None)
        # This runs when target slot is missing and _promote_reserve_to_open_xi().
        if target_slot is None and _promote_reserve_to_open_xi():
            target_slot = (
                next((s for s in bench_slots if isinstance(s, dict) and s.get("player") is None), None)
                or next((s for s in taxi_slots if isinstance(s, dict) and s.get("player") is None), None)
            )
        # This runs when target slot is missing.
        if target_slot is None:
            return None

        target_slot["player"] = pl_copy
        target_slot["round"] = None
        target_slot["pick_label"] = "Traded"
        target_slot["overall_pick"] = None
        target_slot["acquired_via"] = "trade"

    while _promote_reserve_to_open_xi():
        pass

    return xi_slots, bench_slots, taxi_slots


# Handles finalize team trade.
def finalize_team_trade(
    league_code: str,
    user,
    partner_team_id: str,
    left_player_ids: list,
    right_player_ids: list,
) -> tuple[dict | None, str | None]:
    """Validate and execute a two-team player exchange between the user's club and a league club."""
    user_leagues = get_user_leagues(user)
    requested_code = str(league_code or "").strip()
    active_league = next(
        (lg for lg in user_leagues if str(lg.get("code") or "") == requested_code),
        None,
    )
    if not isinstance(active_league, dict):
        active_league = resolve_user_active_league(user)[0]
    if not isinstance(active_league, dict):
        return None, "Please select an active league before finalizing a trade."

    draft_state = active_league.get("draft_state")
    if not isinstance(draft_state, dict) or not isinstance(draft_state.get("rosters"), dict):
        return None, "Complete picks in the Draft Room before finalizing a trade."

    left_team_id = "user"
    right_team_id = str(partner_team_id or "").strip()
    if not right_team_id or right_team_id == left_team_id:
        return None, "Select a valid trade partner."

    league_team_ids = {
        str(tm.get("id"))
        for tm in (active_league.get("teams") or [])
        if isinstance(tm, dict) and tm.get("id") is not None
    }
    if right_team_id not in league_team_ids:
        return None, "That trade partner is not in the active league."

    rosters = draft_state.setdefault("rosters", {})
    bench_rosters = draft_state.setdefault("bench_rosters", {})
    taxi_rosters = draft_state.setdefault("taxi_rosters", {})

    left_xi = _ensure_reserve_slots(rosters, left_team_id, ROSTER_SLOTS_TEMPLATE)
    left_bench = _ensure_reserve_slots(bench_rosters, left_team_id, BENCH_SLOTS_TEMPLATE)
    left_taxi = _ensure_reserve_slots(taxi_rosters, left_team_id, TAXI_SLOTS_TEMPLATE)

    right_xi = _ensure_reserve_slots(rosters, right_team_id, ROSTER_SLOTS_TEMPLATE)
    right_bench = _ensure_reserve_slots(bench_rosters, right_team_id, BENCH_SLOTS_TEMPLATE)
    right_taxi = _ensure_reserve_slots(taxi_rosters, right_team_id, TAXI_SLOTS_TEMPLATE)

    left_entries = [*left_xi, *left_bench, *left_taxi]
    right_entries = [*right_xi, *right_bench, *right_taxi]

    # Handles find selected players.
    def find_selected_players(entries: list[dict], raw_ids: list) -> list[dict]:
        selected_players: list[dict] = []
        seen_ids: set[str] = set()
        for raw_id in raw_ids:
            pid = str(raw_id)
            if not pid or pid in seen_ids:
                return []
            match = next(
                (
                    entry for entry in entries
                    if isinstance(entry, dict)
                    and isinstance(entry.get("player"), dict)
                    and str(entry["player"].get("id")) == pid
                ),
                None,
            )
            if not match:
                return []
            seen_ids.add(pid)
            selected_players.append(copy.deepcopy(match["player"]))
        return selected_players

    left_outgoing = find_selected_players(left_entries, left_player_ids)
    right_outgoing = find_selected_players(right_entries, right_player_ids)
    if not left_outgoing or not right_outgoing:
        return None, "Select at least one signed player from each team."

    team_budget = normalize_team_budget(active_league.get("team_budget"))
    left_team_obj = next(
        (
            tm for tm in (active_league.get("teams") or [])
            if isinstance(tm, dict) and str(tm.get("id")) == left_team_id
        ),
        None,
    )
    right_team_obj = next(
        (
            tm for tm in (active_league.get("teams") or [])
            if isinstance(tm, dict) and str(tm.get("id")) == right_team_id
        ),
        None,
    )
    user_team_name = str(
        (left_team_obj.get("name") if left_team_obj else None)
        or active_league.get("user_team_name")
        or "Your team"
    )
    partner_name = str(
        (right_team_obj.get("name") if right_team_obj else None)
        or "Trade partner"
    )

    left_team_budget = normalize_team_budget(left_team_obj.get("max_budget")) if left_team_obj else team_budget
    right_team_budget = normalize_team_budget(right_team_obj.get("max_budget")) if right_team_obj else team_budget
    left_spent = calculate_squad_spent_budget(draft_state, left_team_id)
    right_spent = calculate_squad_spent_budget(draft_state, right_team_id)

    left_outgoing_value = sum(int(pl.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) for pl in left_outgoing)
    left_incoming_value = sum(int(pl.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) for pl in right_outgoing)
    right_outgoing_value = sum(int(pl.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) for pl in right_outgoing)
    right_incoming_value = sum(int(pl.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) for pl in left_outgoing)

    left_resulting_spent = max(0, left_spent - left_outgoing_value + left_incoming_value)
    right_resulting_spent = max(0, right_spent - right_outgoing_value + right_incoming_value)
    # This runs when left resulting spent is greater than left team budget.
    if left_resulting_spent > left_team_budget:
        return None, f"Trade rejected: {user_team_name} would exceed its {format_budget_millions(left_team_budget)} budget."
    # This runs when right resulting spent is greater than right team budget.
    if right_resulting_spent > right_team_budget:
        return None, f"Trade rejected: {partner_name} would exceed its {format_budget_millions(right_team_budget)} budget."

    from services.football_api import refresh_player_profiles_by_id

    refreshed_profiles, failed_refresh_ids = refresh_player_profiles_by_id(
        [
            player.get("id")
            for player in left_outgoing + right_outgoing
            if not player.get("is_synthetic")
        ]
    )
    preserved_keys = {"contract_value", "contract_label", "proj_pts", "role", "league_id", "league_name", "league_label", "pos_code", "position"}
    for player in left_outgoing + right_outgoing:
        try:
            player_id = int(player.get("id"))
        except (TypeError, ValueError):
            continue
        refreshed_profile = refreshed_profiles.get(player_id)
        # This runs when refreshed profile has the expected dict format.
        if isinstance(refreshed_profile, dict):
            for key, val in refreshed_profile.items():
                # This runs when the budget value is missing or empty.
                if val is None or val == "":
                    continue
                if key in preserved_keys and player.get(key):
                    continue
                player[key] = val

    left_outgoing_ids = {str(pl.get("id")) for pl in left_outgoing}
    right_outgoing_ids = {str(pl.get("id")) for pl in right_outgoing}

    updated_left_squad = _build_post_trade_squad(left_xi, left_bench, left_taxi, left_outgoing_ids, right_outgoing)
    # This runs when updated left squad is missing.
    if updated_left_squad is None:
        return None, f"Trade rejected: {user_team_name} would not have enough open squad slots for those positions."

    updated_right_squad = _build_post_trade_squad(right_xi, right_bench, right_taxi, right_outgoing_ids, left_outgoing)
    # This runs when updated right squad is missing.
    if updated_right_squad is None:
        return None, f"Trade rejected: {partner_name} would not have enough open squad slots for those positions."

    rosters[left_team_id], bench_rosters[left_team_id], taxi_rosters[left_team_id] = updated_left_squad
    rosters[right_team_id], bench_rosters[right_team_id], taxi_rosters[right_team_id] = updated_right_squad

    weekly_locks = draft_state.get("weekly_locks")
    # This runs when weekly locks has the expected dict format.
    if isinstance(weekly_locks, dict):
        for wk_locks in weekly_locks.values():
            if not isinstance(wk_locks, dict):
                continue
            left_locks = wk_locks.get(left_team_id)
            # This runs when left locks has the expected dict format.
            if isinstance(left_locks, dict):
                for pid_str in left_outgoing_ids:
                    left_locks.pop(pid_str, None)
            right_locks = wk_locks.get(right_team_id)
            # This runs when right locks has the expected dict format.
            if isinstance(right_locks, dict):
                for pid_str in right_outgoing_ids:
                    right_locks.pop(pid_str, None)

    trades_log = draft_state.setdefault("trades", [])
    trades_log.append({
        "partner_team_id": right_team_id,
        "partner_team_name": partner_name,
        "sent_players": [copy.deepcopy(pl) for pl in left_outgoing],
        "received_players": [copy.deepcopy(pl) for pl in right_outgoing],
    })

    max_budget = team_budget
    chosen_leagues = normalize_chosen_leagues(
        active_league.get("leagues")
        or draft_state.get("chosen_leagues")
        or FALLBACK_FIRST_DIVISION_LEAGUES[:1]
    )
    synced_teams = sync_teams_chosen_leagues(
        active_league.get("teams") or [],
        chosen_leagues,
        team_budget=max_budget,
        rosters=rosters,
        draft_state=draft_state,
    )
    # This runs when the draft state.get('round 1 order') has the expected list format.
    if isinstance(draft_state.get("round_1_order"), list):
        draft_state["round_1_order"] = sync_teams_chosen_leagues(
            draft_state["round_1_order"],
            chosen_leagues,
            team_budget=max_budget,
            rosters=rosters,
            draft_state=draft_state,
        )

    league_code = str(active_league.get("code") or requested_code)
    state_snapshot = copy.deepcopy(draft_state)
    dbl = (
        League.query.filter_by(code=league_code, creator_id=user.id).first()
        or (League.query.filter_by(id=active_league.get("id")).first() if active_league.get("id") else None)
        or League.query.filter_by(code=league_code).first()
    )
    # This runs when dbl is available.
    if dbl is not None:
        dbl.draft_state = copy.deepcopy(state_snapshot)
        dbl.teams = copy.deepcopy(synced_teams)
        dbl.team_budget = max_budget
        flag_modified(dbl, "draft_state")
        flag_modified(dbl, "teams")
        db.session.commit()

    all_leagues = load_leagues()
    target_json_entry = all_leagues.get(league_code) if isinstance(all_leagues.get(league_code), dict) else dict(active_league)
    target_json_entry["draft_state"] = copy.deepcopy(state_snapshot)
    target_json_entry["teams"] = copy.deepcopy(synced_teams)
    target_json_entry["team_budget"] = max_budget
    all_leagues[league_code] = target_json_entry
    save_leagues(all_leagues)

    active_league["draft_state"] = draft_state
    active_league["teams"] = synced_teams
    updated_summary = build_user_team_view(active_league)
    updated_trade_teams = build_trade_teams_payload(active_league)

    incoming_names = ", ".join(str(pl.get("name") or "Player") for pl in right_outgoing)
    outgoing_names = ", ".join(str(pl.get("name") or "Player") for pl in left_outgoing)
    message = f"Trade finalized with {partner_name}! Acquired {incoming_names} in exchange for {outgoing_names}."

    return {
        "team_registered": True,
        "league_code": league_code,
        "message": message,
        "player_refresh_failed_ids": failed_refresh_ids,
        "team_summary": updated_summary,
        "trade_teams": updated_trade_teams,
        "left_team": updated_trade_teams,
    }, None


# Handles recruit player to user team.
def recruit_player_to_user_team(league_code: str, user, raw_player: dict) -> tuple[dict | None, str | None]:
    """Recruit a player after the draft: fills an open Starting XI slot for that position first, then Bench (5), then Taxi Squad (3)."""
    user_leagues = get_user_leagues(user)
    active_league = next((lg for lg in user_leagues if str(lg["code"]) == str(league_code)), None)
    # This runs when no active league is selected.
    if not active_league:
        return None, "Please create or select an active league first."

    draft_state = active_league.get("draft_state")
    if not isinstance(draft_state, dict) or not draft_state.get("is_complete"):
        return None, "Player recruitment in the Players tab unlocks once your league's draft is complete."

    # This runs when not isinstance(raw player, dict) or raw player.get('id') is missing.
    if not isinstance(raw_player, dict) or raw_player.get("id") is None:
        return None, "Invalid player profile selected."

    try:
        player_id = int(raw_player.get("id"))
    except (TypeError, ValueError):
        return None, "Invalid numeric player ID."

    rosters = draft_state.setdefault("rosters", {})
    user_roster = rosters.get("user")
    if not isinstance(user_roster, list) or len(user_roster) != len(ROSTER_SLOTS_TEMPLATE):
        return None, "Your squad roster could not be loaded."

    bench_rosters = draft_state.setdefault("bench_rosters", {})
    taxi_rosters = draft_state.setdefault("taxi_rosters", {})
    user_bench = _ensure_reserve_slots(bench_rosters, "user", BENCH_SLOTS_TEMPLATE)
    user_taxi = _ensure_reserve_slots(taxi_rosters, "user", TAXI_SLOTS_TEMPLATE)

    team_name_by_id = {
        str(tm.get("id")): str(tm.get("name") or tm.get("id"))
        for tm in (active_league.get("teams") or [])
        if isinstance(tm, dict)
    }
    for roster_bucket in (rosters, bench_rosters, taxi_rosters):
        for tid, t_slots in roster_bucket.items():
            if not isinstance(t_slots, list):
                continue
            for s_item in t_slots:
                pl_existing = s_item.get("player") if isinstance(s_item, dict) else None
                # This runs when pl existing has the expected dict format and pl existing.get('id') is available and (int(pl existing['id']) equals player id).
                if isinstance(pl_existing, dict) and pl_existing.get("id") is not None and int(pl_existing["id"]) == player_id:
                    # This runs when str(tid) equals 'user'.
                    if str(tid) == "user":
                        return None, f"{pl_existing.get('name') or 'That player'} is already on your squad."
                    owner_name = team_name_by_id.get(str(tid), "another club")
                    return None, f"{pl_existing.get('name') or 'That player'} has already been recruited by {owner_name}."

    pos_full, pos_code = _normalize_pos_pair(raw_player.get("pos_code") or raw_player.get("position"))

    # Cascade: open Starting XI slot for that position -> open Bench slot -> open Taxi Squad slot
    open_slot = next(
        (s for s in user_roster if isinstance(s, dict) and s.get("pos_code") == pos_code and s.get("player") is None),
        None,
    )
    # This runs when open slot is missing.
    if open_slot is None:
        open_slot = next((s for s in user_bench if isinstance(s, dict) and s.get("player") is None), None)
    # This runs when open slot is missing.
    if open_slot is None:
        open_slot = next((s for s in user_taxi if isinstance(s, dict) and s.get("player") is None), None)
    # This runs when open slot is missing.
    if open_slot is None:
        return (
            None,
            f"Your squad is completely full (Starting XI, {len(BENCH_SLOTS_TEMPLATE)}-player Bench, and {len(TAXI_SLOTS_TEMPLATE)}-player Taxi Squad).",
        )

    curated_match = None
    for lid, plist in CURATED_LEAGUE_PLAYERS.items():
        for cp in plist:
            # This runs when int(cp.get('id', -1)) equals player id.
            if int(cp.get("id", -1)) == player_id:
                curated_match = cp
                break
        # This runs when curated match.
        if curated_match:
            break

    display_name = (
        (raw_player.get("name") or "").strip()
        or " ".join(filter(None, [raw_player.get("firstname"), raw_player.get("lastname")])).strip()
        or (curated_match.get("name") if curated_match else "Unknown Player")
    )
    proj_pts = float(
        raw_player.get("proj_pts")
        or (curated_match.get("proj_pts") if curated_match else 0)
        or {"ATT": 210.0, "MID": 202.0, "DEF": 185.0, "GK": 176.0}.get(pos_code, 195.0)
    )

    chosen_leagues = active_league.get("leagues") or []
    eligible_league_ids = [str(lg.get("id")) for lg in chosen_leagues if isinstance(lg, dict) and lg.get("id")]
    # This runs when eligible league ids.
    if eligible_league_ids:
        from services.football_api import _ensure_league_bounds_initialized
        _ensure_league_bounds_initialized(eligible_league_ids)

    candidate_for_valuation = {
        "id": player_id,
        "name": display_name,
        "position": pos_full,
        "pos_code": pos_code,
        "proj_pts": round(proj_pts, 1),
    }
    valued_player = resolve_players_batch_contracts(
        [candidate_for_valuation],
        league_ids=eligible_league_ids,
        max_network_lookups=1,
    )[0]
    contract_cost = int(valued_player.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
    contract_label = format_contract_value(contract_cost)

    # Check user's remaining budget across Starting XI + Bench + Taxi against the player's contract valuation
    max_budget = normalize_team_budget(active_league.get("team_budget"))
    spent_budget = calculate_squad_spent_budget(draft_state, "user", rosters=rosters)
    remaining_budget = max(0, max_budget - spent_budget)

    # This runs when the remaining budget is less than contract cost.
    if remaining_budget < contract_cost:
        return (
            None,
            f"Insufficient available budget: {format_budget_millions(remaining_budget)} remaining, {contract_label} contract required for {display_name}.",
        )

    recruited_player = {
        "id": player_id,
        "name": display_name,
        "firstname": raw_player.get("firstname") or "",
        "lastname": raw_player.get("lastname") or "",
        "role": raw_player.get("role") or (curated_match.get("role") if curated_match else f"{pos_full} • Recruited Call-Up"),
        "position": pos_full,
        "pos_code": pos_code,
        "age": raw_player.get("age") or (curated_match.get("age") if curated_match else None),
        "nationality": raw_player.get("nationality") or (curated_match.get("nationality") if curated_match else "International"),
        "photo": raw_player.get("photo") or f"https://media.api-sports.io/football/players/{player_id}.png",
        "league_name": raw_player.get("league_name") or "Post-Draft Call-Up",
        "league_label": raw_player.get("league_label") or "Recruited • Players Tab",
        "proj_pts": round(proj_pts, 1),
        "contract_value": contract_cost,
        "contract_label": contract_label,
    }

    open_slot["player"] = recruited_player
    open_slot["round"] = None
    open_slot["pick_label"] = "Recruited"
    open_slot["acquired_via"] = "players_tab"

    signings = draft_state.setdefault("post_draft_signings", [])
    signings.append({
        "team_id": "user",
        "team_name": active_league.get("user_team_name"),
        "slot_filled": open_slot.get("slot"),
        "contract_value": contract_cost,
        "contract_label": contract_label,
        "player": recruited_player,
    })

    synced_teams = sync_teams_chosen_leagues(
        active_league.get("teams") or [],
        chosen_leagues,
        team_budget=max_budget,
        rosters=rosters,
        draft_state=draft_state,
    )
    # This runs when the draft state.get('round 1 order') has the expected list format.
    if isinstance(draft_state.get("round_1_order"), list):
        draft_state["round_1_order"] = sync_teams_chosen_leagues(
            draft_state["round_1_order"],
            chosen_leagues,
            team_budget=max_budget,
            rosters=rosters,
            draft_state=draft_state,
        )

    # Persist to SQLite and leagues.json
    state_snapshot = copy.deepcopy(draft_state)
    dbl = League.query.filter_by(code=str(league_code)).first()
    # This runs when dbl is available.
    if dbl is not None:
        dbl.draft_state = copy.deepcopy(state_snapshot)
        dbl.teams = copy.deepcopy(synced_teams)
        dbl.team_budget = max_budget
        flag_modified(dbl, "draft_state")
        flag_modified(dbl, "teams")
        db.session.commit()

    all_leagues = load_leagues()
    # This runs when str(league code) is included in the available leagues and the available leagues[str(league code)] has the expected dict format.
    if str(league_code) in all_leagues and isinstance(all_leagues[str(league_code)], dict):
        all_leagues[str(league_code)]["draft_state"] = copy.deepcopy(state_snapshot)
        all_leagues[str(league_code)]["teams"] = copy.deepcopy(synced_teams)
        all_leagues[str(league_code)]["team_budget"] = max_budget
        save_leagues(all_leagues)

    active_league["draft_state"] = draft_state
    active_league["teams"] = synced_teams
    updated_summary = build_user_team_view(active_league)

    return {
        "recruited_player": recruited_player,
        "slot_filled": open_slot.get("slot"),
        "team_summary": updated_summary,
    }, None


# Handles manage user squad player.
def manage_user_squad_player(
    league_code: str,
    user,
    player_id: int,
    target_action: str,
    source_slot_name: str | None = None,
) -> tuple[dict | None, str | None]:
    """Move a signed player on the user's squad between Starting XI, Bench, and Taxi Squad, or release them."""
    action_key = (target_action or "").strip().lower()
    if action_key not in ("xi", "bench", "taxi", "release"):
        return None, "Invalid squad action requested."

    user_leagues = get_user_leagues(user)
    requested_code = str(league_code or "").strip()
    active_league = next(
        (lg for lg in user_leagues if str(lg.get("code") or "") == requested_code),
        None,
    )
    if not isinstance(active_league, dict):
        active_league = resolve_user_active_league(user)[0]
    if not isinstance(active_league, dict):
        return None, "Please select an active league first."

    draft_state = active_league.get("draft_state")
    if not isinstance(draft_state, dict) or not isinstance(draft_state.get("rosters"), dict):
        return None, "Your squad roster could not be loaded."

    try:
        target_pid = int(player_id)
    except (TypeError, ValueError):
        return None, "Invalid player ID."

    rosters = draft_state.setdefault("rosters", {})
    bench_rosters = draft_state.setdefault("bench_rosters", {})
    taxi_rosters = draft_state.setdefault("taxi_rosters", {})

    user_xi = _ensure_reserve_slots(rosters, "user", ROSTER_SLOTS_TEMPLATE)
    user_bench = _ensure_reserve_slots(bench_rosters, "user", BENCH_SLOTS_TEMPLATE)
    user_taxi = _ensure_reserve_slots(taxi_rosters, "user", TAXI_SLOTS_TEMPLATE)

    current_bucket = None
    source_slot = None
    wanted_slot = (source_slot_name or "").strip()

    for bucket_name, slot_list in (("xi", user_xi), ("bench", user_bench), ("taxi", user_taxi)):
        for slot_entry in slot_list:
            pl = slot_entry.get("player") if isinstance(slot_entry, dict) else None
            # This runs when not isinstance(pl, dict) or pl.get('id') is missing.
            if not isinstance(pl, dict) or pl.get("id") is None:
                continue
            # This runs when int(pl['id']) equals target pid.
            if int(pl["id"]) == target_pid:
                if not wanted_slot or str(slot_entry.get("slot") or "") == wanted_slot:
                    current_bucket = bucket_name
                    source_slot = slot_entry
                    break
        # This runs when source slot is available.
        if source_slot is not None:
            break

    # This runs when source slot is missing.
    if source_slot is None:
        for bucket_name, slot_list in (("xi", user_xi), ("bench", user_bench), ("taxi", user_taxi)):
            for slot_entry in slot_list:
                pl = slot_entry.get("player") if isinstance(slot_entry, dict) else None
                # This runs when pl has the expected dict format and pl.get('id') is available and (int(pl['id']) equals target pid).
                if isinstance(pl, dict) and pl.get("id") is not None and int(pl["id"]) == target_pid:
                    current_bucket = bucket_name
                    source_slot = slot_entry
                    break
            # This runs when source slot is available.
            if source_slot is not None:
                break

    # This runs when source slot is missing or empty.
    if source_slot is None or current_bucket is None:
        return None, "That player is not currently on your squad."

    # This runs when action key equals current bucket.
    if action_key == current_bucket:
        return None, "That player is already in that squad group."

    player_copy = copy.deepcopy(source_slot["player"])
    pos_full, pos_code = _normalize_pos_pair(
        player_copy.get("pos_code")
        or player_copy.get("position")
        or (source_slot.get("pos_code") if current_bucket == "xi" else None)
    )
    player_copy["pos_code"] = pos_code
    player_copy["position"] = player_copy.get("position") or pos_full
    c_val = int(player_copy.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
    c_label = player_copy.get("contract_label") or format_contract_value(c_val)
    player_copy["contract_value"] = c_val
    player_copy["contract_label"] = c_label
    player_name = str(player_copy.get("name") or "Player")

    saved_meta = {
        "round": source_slot.get("round"),
        "pick_label": source_slot.get("pick_label"),
        "overall_pick": source_slot.get("overall_pick"),
        "acquired_via": source_slot.get("acquired_via"),
    }

    # Handles clear slot.
    def _clear_slot(slot_dict: dict) -> None:
        slot_dict["player"] = None
        slot_dict["round"] = None
        slot_dict["pick_label"] = None
        slot_dict.pop("overall_pick", None)
        slot_dict["acquired_via"] = None

    # This runs when action key equals 'release'.
    if action_key == "release":
        _clear_slot(source_slot)
        message = f"Released {player_name} from your squad ({c_label} freed)."
    else:
        # This runs when action key equals 'bench'.
        if action_key == "bench":
            dest_slot = next((s for s in user_bench if isinstance(s, dict) and s.get("player") is None), None)
            # This runs when dest slot is missing.
            if dest_slot is None:
                return None, f"Your Bench is full ({len(BENCH_SLOTS_TEMPLATE)}/{len(BENCH_SLOTS_TEMPLATE)} slots filled)."
            dest_group_label = "Bench"
        # This runs when action key equals 'taxi'.
        elif action_key == "taxi":
            dest_slot = next((s for s in user_taxi if isinstance(s, dict) and s.get("player") is None), None)
            # This runs when dest slot is missing.
            if dest_slot is None:
                return None, f"Your Taxi Squad is full ({len(TAXI_SLOTS_TEMPLATE)}/{len(TAXI_SLOTS_TEMPLATE)} slots filled)."
            dest_group_label = "Taxi Squad"
        else:
            dest_slot = next(
                (s for s in user_xi if isinstance(s, dict) and s.get("pos_code") == pos_code and s.get("player") is None),
                None,
            )
            # This runs when dest slot is missing.
            if dest_slot is None:
                return None, f"All {pos_code} slots in your Starting XI are full."
            dest_group_label = "Starting XI"

        _clear_slot(source_slot)
        dest_slot["player"] = player_copy
        dest_slot["round"] = saved_meta["round"]
        dest_slot["pick_label"] = saved_meta["pick_label"]
        # This runs when saved meta['overall pick'] is available.
        if saved_meta["overall_pick"] is not None:
            dest_slot["overall_pick"] = saved_meta["overall_pick"]
        dest_slot["acquired_via"] = saved_meta["acquired_via"]
        message = f"Moved {player_name} to {dest_group_label} ({dest_slot.get('slot')})."

    # This runs when current bucket equals 'xi' or action key equals 'release'.
    if current_bucket == "xi" or action_key == "release":
        weekly_locks = draft_state.get("weekly_locks")
        # This runs when weekly locks has the expected dict format.
        if isinstance(weekly_locks, dict):
            for wk_locks in weekly_locks.values():
                # This runs when wk locks has the expected dict format.
                if isinstance(wk_locks, dict):
                    user_locks = wk_locks.get("user")
                    # This runs when the user locked selections has the expected dict format.
                    if isinstance(user_locks, dict):
                        user_locks.pop(str(target_pid), None)

    max_budget = normalize_team_budget(active_league.get("team_budget"))
    chosen_leagues = normalize_chosen_leagues(
        active_league.get("leagues")
        or draft_state.get("chosen_leagues")
        or FALLBACK_FIRST_DIVISION_LEAGUES[:1]
    )
    synced_teams = sync_teams_chosen_leagues(
        active_league.get("teams") or [],
        chosen_leagues,
        team_budget=max_budget,
        rosters=rosters,
        draft_state=draft_state,
    )
    # This runs when the draft state.get('round 1 order') has the expected list format.
    if isinstance(draft_state.get("round_1_order"), list):
        draft_state["round_1_order"] = sync_teams_chosen_leagues(
            draft_state["round_1_order"],
            chosen_leagues,
            team_budget=max_budget,
            rosters=rosters,
            draft_state=draft_state,
        )

    resolved_code = str(active_league.get("code") or requested_code)
    state_snapshot = copy.deepcopy(draft_state)
    dbl = (
        League.query.filter_by(code=resolved_code, creator_id=user.id).first()
        or (League.query.filter_by(id=active_league.get("id")).first() if active_league.get("id") else None)
        or League.query.filter_by(code=resolved_code).first()
    )
    # This runs when dbl is available.
    if dbl is not None:
        dbl.draft_state = copy.deepcopy(state_snapshot)
        dbl.teams = copy.deepcopy(synced_teams)
        dbl.team_budget = max_budget
        flag_modified(dbl, "draft_state")
        flag_modified(dbl, "teams")
        db.session.commit()

    all_leagues = load_leagues()
    target_json_entry = all_leagues.get(resolved_code) if isinstance(all_leagues.get(resolved_code), dict) else dict(active_league)
    target_json_entry["draft_state"] = copy.deepcopy(state_snapshot)
    target_json_entry["teams"] = copy.deepcopy(synced_teams)
    target_json_entry["team_budget"] = max_budget
    all_leagues[resolved_code] = target_json_entry
    save_leagues(all_leagues)

    active_league["draft_state"] = draft_state
    active_league["teams"] = synced_teams
    updated_summary = build_user_team_view(active_league)

    return {
        "ok": True,
        "action": action_key,
        "message": message,
        "team_summary": updated_summary,
    }, None


# Handles update team customization.
def update_team_customization(league_code, user, new_name, new_color):
    # Validate customization values
    new_name = (new_name or "").strip()
    new_color = (new_color or "").strip().lower()
    requested_code = str(league_code or "").strip()

    if not new_name:
        return "Please enter a team name."

    # This runs when the number of new name is greater than 100.
    if len(new_name) > 100:
        return "Team name cannot exceed 100 characters."

    if not re.fullmatch(r"#[0-9a-fA-F]{6}", new_color):
        return "Please select a valid logo color."

    if not requested_code:
        return "League not found."

    # Load existing user leagues first (ensures DB/JSON codes are synced)
    user_leagues = get_user_leagues(user)
    active_league = next(
        (lg for lg in user_leagues if str(lg.get("code")) == requested_code),
        None,
    )
    # This runs when the active league is missing.
    if active_league is None:
        return "League not found."

    league = (
        League.query.filter_by(code=requested_code, creator_id=user.id).first()
        or (League.query.filter_by(id=active_league.get("id"), creator_id=user.id).first() if active_league.get("id") else None)
    )
    # This runs when the league is missing.
    if league is None:
        return "League not found."

    teams = copy.deepcopy(active_league.get("teams") or [])
    user_team = next(
        (team for team in teams if isinstance(team, dict) and (team.get("id") == "user" or team.get("is_user"))),
        None,
    )
    # This runs when the user team is missing.
    if user_team is None:
        return "Team not found."

    # Update team customization
    user_team["name"] = new_name
    user_team["logo_color"] = new_color

    # Keep draft_state team metadata in sync if a draft exists
    draft_state = copy.deepcopy(active_league.get("draft_state")) if isinstance(active_league.get("draft_state"), dict) else None
    # This runs when the draft state has the expected dict format.
    if isinstance(draft_state, dict):
        for order_team in (draft_state.get("round_1_order") or []):
            if isinstance(order_team, dict) and (order_team.get("id") == "user" or order_team.get("is_user")):
                order_team["name"] = new_name
                order_team["logo_color"] = new_color
        for pk in (draft_state.get("picks") or []):
            # This runs when a draft pick has the expected dict format and (a draft pick.get('team id') equals 'user' or a draft pick.get('is user')).
            if isinstance(pk, dict) and (pk.get("team_id") == "user" or pk.get("is_user")):
                pk["team_name"] = new_name
        for sg in (draft_state.get("post_draft_signings") or []):
            # This runs when a squad selection has the expected dict format and a squad selection.get('team id') equals 'user'.
            if isinstance(sg, dict) and sg.get("team_id") == "user":
                sg["team_name"] = new_name

    # Save changes to SQLite
    league.user_team_name = new_name
    league.teams = teams
    flag_modified(league, "teams")
    # This runs when the draft state is available.
    if draft_state is not None:
        league.draft_state = draft_state
        flag_modified(league, "draft_state")

    db.session.commit()

    # Synchronize changes with leagues.json
    all_leagues = load_leagues()
    if requested_code in all_leagues and isinstance(all_leagues[requested_code], dict):
        all_leagues[requested_code]["user_team_name"] = new_name
        all_leagues[requested_code]["teams"] = copy.deepcopy(teams)
        bot_names = all_leagues[requested_code].get("bot_team_names") or []
        if isinstance(bot_names, list):
            all_leagues[requested_code]["team_names"] = [new_name, *bot_names]
        # This runs when the draft state is available.
        if draft_state is not None:
            all_leagues[requested_code]["draft_state"] = copy.deepcopy(draft_state)
        save_leagues(all_leagues)

    get_user_leagues(user)
    return None

