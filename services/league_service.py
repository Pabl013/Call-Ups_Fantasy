import copy
import json
import os
import secrets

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


def format_budget_millions(amount: int | float | None) -> str:
    val = float(amount if amount is not None else DEFAULT_TEAM_BUDGET)
    return f"${val / 1_000_000:.1f}M"


def normalize_team_budget(raw_budget) -> int:
    if raw_budget is None:
        return DEFAULT_TEAM_BUDGET
    try:
        val = int(round(float(raw_budget)))
    except (TypeError, ValueError):
        return DEFAULT_TEAM_BUDGET
    # If stored in millions (e.g. 100), scale to dollars
    if 0 < val <= MAX_TEAM_BUDGET_MILLIONS * 10:
        val = val * 1_000_000
    min_dollars = MIN_TEAM_BUDGET_MILLIONS * 1_000_000
    max_dollars = MAX_TEAM_BUDGET_MILLIONS * 1_000_000
    if val <= 0:
        return DEFAULT_TEAM_BUDGET
    return max(min_dollars, min(max_dollars, val))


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


def _normalize_pos_pair(raw_pos: str | None) -> tuple[str, str]:
    cleaned = (raw_pos or "").strip()
    if cleaned.upper() in {"ATT", "MID", "DEF", "GK"}:
        code = cleaned.upper()
        full_map = {"ATT": "Attacker", "MID": "Midfielder", "DEF": "Defender", "GK": "Goalkeeper"}
        return full_map[code], code
    lower = cleaned.lower()
    for key, val in POSITION_CODE_MAP.items():
        if key in lower:
            return val
    return ("Midfielder", "MID")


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


def calculate_squad_spent_budget(draft_state: dict | None, team_id: str, rosters: dict[str, list[dict]] | None = None) -> int:
    resolved_rosters = rosters if isinstance(rosters, dict) else (
        draft_state.get("rosters") if isinstance(draft_state, dict) and isinstance(draft_state.get("rosters"), dict) else {}
    )
    spent = calculate_roster_spent_budget(resolved_rosters.get(team_id))
    if isinstance(draft_state, dict):
        bench_map = draft_state.get("bench_rosters")
        if isinstance(bench_map, dict):
            spent += calculate_roster_spent_budget(bench_map.get(team_id))
        taxi_map = draft_state.get("taxi_rosters")
        if isinstance(taxi_map, dict):
            spent += calculate_roster_spent_budget(taxi_map.get(team_id))
    return spent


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
        updated_tm["eligible_league_ids"] = list(league_ids)
        updated_tm["eligible_leagues"] = [dict(lg) for lg in norm_leagues]

        max_b = resolved_league_budget if resolved_league_budget is not None else normalize_team_budget(updated_tm.get("max_budget"))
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


def upgrade_draft_state_contracts(
    draft_state: dict,
    chosen_leagues: list[dict] | None,
    total_teams: int = 8,
) -> bool:
    """Recompute player contract valuations across an existing draft_state (rosters, bench, taxi, picks, signings)."""
    if not isinstance(draft_state, dict):
        return False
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

    def _strip_accents(s: str) -> str:
        return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii").lower().strip()

    def _name_sig(name: str) -> tuple[str, str]:
        cleaned = _strip_accents(name).replace(".", " ")
        parts = [tok for tok in cleaned.split() if tok]
        if not parts:
            return ("", "")
        if len(parts) == 1:
            return ("", parts[0])
        return (parts[0][0], parts[-1])

    pool_by_sig: dict[tuple[str, str, str], int] = {}
    for p in pool:
        if isinstance(p, dict) and p.get("name") and p.get("contract_value") is not None:
            f_init, surname = _name_sig(str(p["name"]))
            sig_key = (str(p.get("league_id") or ""), f_init, surname)
            if surname and sig_key not in pool_by_sig:
                pool_by_sig[sig_key] = int(p["contract_value"])

    extra_players: dict[str, dict] = {}

    def _collect_missing(pl: dict | None) -> None:
        if isinstance(pl, dict) and pl.get("id") is not None:
            pid_s = str(pl["id"])
            if pid_s in value_by_pid:
                return
            f_init, surname = _name_sig(str(pl.get("name") or ""))
            sig_key = (str(pl.get("league_id") or ""), f_init, surname)
            if surname and sig_key in pool_by_sig:
                value_by_pid[pid_s] = pool_by_sig[sig_key]
                return
            if pid_s not in extra_players:
                pl_copy = dict(pl)
                try:
                    if int(pl_copy["id"]) >= 1_000_000:
                        pl_copy["is_synthetic"] = True
                except (TypeError, ValueError):
                    pass
                extra_players[pid_s] = pl_copy

    for bucket_name in ("rosters", "bench_rosters", "taxi_rosters"):
        bucket = draft_state.get(bucket_name)
        if isinstance(bucket, dict):
            for slots in bucket.values():
                if isinstance(slots, list):
                    for s_entry in slots:
                        if isinstance(s_entry, dict):
                            _collect_missing(s_entry.get("player"))

    for pk in (draft_state.get("picks") or []):
        if isinstance(pk, dict):
            _collect_missing(pk.get("player"))

    for sg in (draft_state.get("post_draft_signings") or []):
        if isinstance(sg, dict):
            _collect_missing(sg.get("player"))

    if extra_players:
        resolved_extras = resolve_players_batch_contracts(
            list(extra_players.values()),
            league_ids=league_ids,
            max_network_lookups=2,
        )
        for rp in resolved_extras:
            if rp.get("id") is not None:
                value_by_pid[str(rp["id"])] = int(rp["contract_value"])

    def _apply_to_player(pl: dict | None) -> int | None:
        if not isinstance(pl, dict) or pl.get("id") is None:
            return None
        v_i = int(value_by_pid.get(str(pl["id"]), MIN_PLAYER_CONTRACT_VALUE))
        pl["contract_value"] = v_i
        pl["contract_label"] = format_contract_value(v_i)
        return v_i

    for bucket_name in ("rosters", "bench_rosters", "taxi_rosters"):
        bucket = draft_state.get(bucket_name)
        if isinstance(bucket, dict):
            for slots in bucket.values():
                if isinstance(slots, list):
                    for s_entry in slots:
                        if isinstance(s_entry, dict) and isinstance(s_entry.get("player"), dict):
                            _apply_to_player(s_entry["player"])

    for pk in (draft_state.get("picks") or []):
        if isinstance(pk, dict) and not pk.get("passed") and isinstance(pk.get("player"), dict):
            v_i = _apply_to_player(pk["player"])
            if v_i is not None:
                pk["contract_value"] = v_i
                pk["contract_label"] = format_contract_value(v_i)

    for sg in (draft_state.get("post_draft_signings") or []):
        if isinstance(sg, dict) and isinstance(sg.get("player"), dict):
            v_i = _apply_to_player(sg["player"])
            if v_i is not None:
                sg["contract_value"] = v_i
                sg["contract_label"] = format_contract_value(v_i)

    draft_state["contract_valuation_version"] = CONTRACT_VALUATION_VERSION
    return True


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
                if isinstance(raw_teams, list) and len(raw_teams) == bot_count + 1:
                    teams_list = sync_teams_chosen_leagues(raw_teams, leagues_list, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state_val)
                else:
                    teams_list = build_league_teams(user_team, bot_names, user.username, leagues_list, team_budget=team_budget)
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

        def _ds_progress_key(ds_obj: dict) -> tuple[int, int, int]:
            locks_root = ds_obj.get("weekly_locks") if isinstance(ds_obj.get("weekly_locks"), dict) else {}
            lock_total = sum(
                len(t_map)
                for wk_map in locks_root.values() if isinstance(wk_map, dict)
                for t_map in wk_map.values() if isinstance(t_map, dict)
            )
            return (
                int(ds_obj.get("current_pick_index") or 0),
                len(ds_obj.get("post_draft_signings") or []),
                lock_total,
            )

        db_ds = dbl.draft_state if isinstance(dbl.draft_state, dict) else None
        json_ds = json_entry.get("draft_state") if isinstance(json_entry.get("draft_state"), dict) else None
        if db_ds and json_ds:
            draft_state = copy.deepcopy(json_ds if _ds_progress_key(json_ds) > _ds_progress_key(db_ds) else db_ds)
        else:
            draft_state = copy.deepcopy(db_ds or json_ds)

        if isinstance(draft_state, dict) and draft_state.get("contract_valuation_version") != CONTRACT_VALUATION_VERSION:
            if upgrade_draft_state_contracts(draft_state, chosen_leagues, total_teams=bot_count + 1):
                db_updated = True
                json_updated = True

        rosters_map = draft_state.get("rosters") if isinstance(draft_state, dict) else None

        raw_teams = dbl.teams or json_entry.get("teams")
        if not isinstance(raw_teams, list) or len(raw_teams) != bot_count + 1:
            teams = build_league_teams(user_team_name, bot_team_names, user.username, chosen_leagues, team_budget=team_budget)
            if rosters_map:
                teams = sync_teams_chosen_leagues(teams, chosen_leagues, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state)
        else:
            teams = sync_teams_chosen_leagues(raw_teams, chosen_leagues, team_budget=team_budget, rosters=rosters_map, draft_state=draft_state)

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
    session.pop("league_config", None)
    return active_league, user_leagues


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
        if user_tm and user_tm.get("max_budget"):
            max_budget = normalize_team_budget(user_tm.get("max_budget"))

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
        if pk.get("is_user") or str(pk.get("team_id")) == "user":
            pl = pk.get("player")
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
        if pl:
            if pl.get("id") is not None:
                user_player_ids.append(pl["id"])
            p_pos = pl.get("pos_code") or slot["pos_code"]
            if p_pos in counts_by_pos:
                counts_by_pos[p_pos] += 1
            drafted_players.append(slot)

    for slot in bench_slots:
        pl = slot["player"]
        if pl:
            if pl.get("id") is not None:
                user_player_ids.append(pl["id"])
            bench_players.append(slot)

    for slot in taxi_slots:
        pl = slot["player"]
        if pl:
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


def _ensure_reserve_slots(rosters_bucket: dict, team_id: str, template: list[dict]) -> list[dict]:
    existing = rosters_bucket.get(team_id)
    if isinstance(existing, list) and len(existing) == len(template):
        return existing
    fresh = [
        {"slot": s["slot"], "pos_code": s["pos_code"], "player": None, "round": None, "pick_label": None, "acquired_via": None}
        for s in template
    ]
    rosters_bucket[team_id] = fresh
    return fresh


def recruit_player_to_user_team(league_code: str, user, raw_player: dict) -> tuple[dict | None, str | None]:
    """Recruit a player after the draft: fills an open Starting XI slot for that position first, then Bench (5), then Taxi Squad (3)."""
    user_leagues = get_user_leagues(user)
    active_league = next((lg for lg in user_leagues if str(lg["code"]) == str(league_code)), None)
    if not active_league:
        return None, "Please create or select an active league first."

    draft_state = active_league.get("draft_state")
    if not isinstance(draft_state, dict) or not draft_state.get("is_complete"):
        return None, "Player recruitment in the Players tab unlocks once your league's draft is complete."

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

    # Check if this player is already signed by any team in this league (Starting XI, Bench, or Taxi)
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
                if isinstance(pl_existing, dict) and pl_existing.get("id") is not None and int(pl_existing["id"]) == player_id:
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
    if open_slot is None:
        open_slot = next((s for s in user_bench if isinstance(s, dict) and s.get("player") is None), None)
    if open_slot is None:
        open_slot = next((s for s in user_taxi if isinstance(s, dict) and s.get("player") is None), None)
    if open_slot is None:
        return (
            None,
            f"Your squad is completely full (Starting XI, {len(BENCH_SLOTS_TEMPLATE)}-player Bench, and {len(TAXI_SLOTS_TEMPLATE)}-player Taxi Squad).",
        )

    curated_match = None
    for lid, plist in CURATED_LEAGUE_PLAYERS.items():
        for cp in plist:
            if int(cp.get("id", -1)) == player_id:
                curated_match = cp
                break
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
    if dbl is not None:
        dbl.draft_state = copy.deepcopy(state_snapshot)
        dbl.teams = copy.deepcopy(synced_teams)
        dbl.team_budget = max_budget
        flag_modified(dbl, "draft_state")
        flag_modified(dbl, "teams")
        db.session.commit()

    all_leagues = load_leagues()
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


def migrate_all_stored_leagues_contracts() -> int:
    """Upgrade all existing leagues in SQLite and `leagues.json` to specification-based contract values."""
    migrated_count = 0
    all_leagues = load_leagues()
    json_changed = False

    for code, entry in list(all_leagues.items()):
        if not isinstance(entry, dict):
            continue
        ds = entry.get("draft_state")
        if isinstance(ds, dict) and ds.get("contract_valuation_version") != CONTRACT_VALUATION_VERSION:
            chosen = normalize_chosen_leagues(entry.get("leagues") or ds.get("chosen_leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])
            bot_count = int(entry.get("bot_count") or 7)
            team_budget = normalize_team_budget(entry.get("team_budget"))
            if upgrade_draft_state_contracts(ds, chosen, total_teams=bot_count + 1):
                rosters_map = ds.get("rosters") if isinstance(ds.get("rosters"), dict) else None
                if isinstance(entry.get("teams"), list):
                    entry["teams"] = sync_teams_chosen_leagues(entry["teams"], chosen, team_budget=team_budget, rosters=rosters_map, draft_state=ds)
                if isinstance(ds.get("round_1_order"), list):
                    ds["round_1_order"] = sync_teams_chosen_leagues(ds["round_1_order"], chosen, team_budget=team_budget, rosters=rosters_map, draft_state=ds)
                json_changed = True
                migrated_count += 1

    db_changed = False
    for dbl in League.query.all():
        ds = copy.deepcopy(dbl.draft_state) if isinstance(dbl.draft_state, dict) else None
        if isinstance(ds, dict) and ds.get("contract_valuation_version") != CONTRACT_VALUATION_VERSION:
            chosen = normalize_chosen_leagues(dbl.football_leagues or ds.get("chosen_leagues") or FALLBACK_FIRST_DIVISION_LEAGUES[:1])
            bot_count = int(dbl.number_of_bots or 7)
            team_budget = normalize_team_budget(dbl.team_budget)
            if upgrade_draft_state_contracts(ds, chosen, total_teams=bot_count + 1):
                rosters_map = ds.get("rosters") if isinstance(ds.get("rosters"), dict) else None
                dbl.draft_state = copy.deepcopy(ds)
                flag_modified(dbl, "draft_state")
                if isinstance(dbl.teams, list):
                    dbl.teams = sync_teams_chosen_leagues(dbl.teams, chosen, team_budget=team_budget, rosters=rosters_map, draft_state=ds)
                    flag_modified(dbl, "teams")
                db_changed = True
                if str(dbl.code) in all_leagues and isinstance(all_leagues[str(dbl.code)], dict):
                    all_leagues[str(dbl.code)]["draft_state"] = copy.deepcopy(ds)
                    if isinstance(dbl.teams, list):
                        all_leagues[str(dbl.code)]["teams"] = copy.deepcopy(dbl.teams)
                    json_changed = True

    if db_changed:
        db.session.commit()
    if json_changed:
        save_leagues(all_leagues)
    return migrated_count


