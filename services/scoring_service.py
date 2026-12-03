# Calculates player and match fantasy scores.
import hashlib
import requests

from config import BASE_URL, HEADERS
from constants import POSITION_CODE_MAP
from services.cache_service import get_cached, set_cached


GOAL_POINTS_BY_POS = {
    "ATT": 4,
    "MID": 5,
    "DEF": 6,
    "GK": 10,
}

CLEAN_SHEET_POINTS_BY_POS = {
    "ATT": 0,
    "MID": 1,
    "DEF": 4,
    "GK": 4,
}

SHOTS_ON_TARGET_POINTS_BY_POS = {
    "ATT": 2,
    "MID": 1,
    "DEF": 0,
    "GK": 0,
}

DA_THRESHOLD_BY_POS = {
    "ATT": 12,
    "MID": 10,
    "DEF": 8,
}

# Realistic weighted scoreline pool for deterministic finished fallback fixtures
_FALLBACK_SCORELINES: list[tuple[int, int]] = [
    (1, 0),
    (2, 1),
    (1, 1),
    (2, 0),
    (0, 1),
    (0, 0),
    (3, 1),
    (1, 2),
    (2, 2),
    (3, 0),
    (0, 2),
    (3, 2),
    (1, 0),
    (2, 0),
    (2, 1),
    (0, 1),
]


# Handles det int.
def _det_int(seed: str) -> int:
    return int(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8], 16)


# Handles normalize pos code.
def normalize_pos_code(pos_code: str | None, position_label: str | None = None) -> str:
    raw = (pos_code or "").strip().upper()
    # This runs when raw is included in ('att', 'mid', 'def', 'gk').
    if raw in ("ATT", "MID", "DEF", "GK"):
        return raw
    # This runs when position label.
    if position_label:
        mapped = POSITION_CODE_MAP.get(position_label.strip())
        # This runs when mapped is included in ('att', 'mid', 'def', 'gk').
        if mapped in ("ATT", "MID", "DEF", "GK"):
            return mapped
    return "MID"


# Handles safe int.
def _safe_int(value) -> int:
    # This runs when value is missing or empty.
    if value is None or value == "":
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


# Handles parse optional float.
def _parse_optional_float(value) -> float | None:
    # This runs when value is missing or empty.
    if value is None or value == "":
        return None
    # This runs when value has the expected str format.
    if isinstance(value, str):
        cleaned = value.strip().rstrip("%").strip()
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# Handles calculate match fantasy points.
def calculate_match_fantasy_points(
    raw_stats: dict | None,
    pos_code: str = "MID",
    team_conceded: int | None = None,
    own_goals: int = 0,
) -> dict:
    """
    Calculate single-match fantasy points for a player strictly following `fantasy_point_system.md`.
    Accepts either an API-Football `/fixtures/players` `statistics[0]` sub-dictionary OR a flat stat dictionary.
    """
    pos = normalize_pos_code(pos_code)
    if not isinstance(raw_stats, dict):
        return {
            "points": 0,
            "played": False,
            "minutes": 0,
            "summary": "DNP (0')",
            "breakdown": {},
        }

    has_nested = any(
        isinstance(raw_stats.get(k), dict)
        for k in ("games", "goals", "passes", "tackles", "dribbles", "shots", "cards", "penalty")
    )

    games_obj = raw_stats.get("games") if isinstance(raw_stats.get("games"), dict) else {}
    goals_obj = raw_stats.get("goals") if isinstance(raw_stats.get("goals"), dict) else {}
    passes_obj = raw_stats.get("passes") if isinstance(raw_stats.get("passes"), dict) else {}
    tackles_obj = raw_stats.get("tackles") if isinstance(raw_stats.get("tackles"), dict) else {}
    dribbles_obj = raw_stats.get("dribbles") if isinstance(raw_stats.get("dribbles"), dict) else {}
    shots_obj = raw_stats.get("shots") if isinstance(raw_stats.get("shots"), dict) else {}
    cards_obj = raw_stats.get("cards") if isinstance(raw_stats.get("cards"), dict) else {}
    penalty_obj = raw_stats.get("penalty") if isinstance(raw_stats.get("penalty"), dict) else {}

    minutes = _safe_int(games_obj.get("minutes") if has_nested else raw_stats.get("minutes"))
    if minutes <= 0:
        return {
            "points": 0,
            "played": False,
            "minutes": 0,
            "summary": "DNP (0')",
            "breakdown": {},
        }

    goals = _safe_int(goals_obj.get("total") if "total" in goals_obj else raw_stats.get("goals"))
    assists = _safe_int(goals_obj.get("assists") if "assists" in goals_obj else raw_stats.get("assists"))
    saves = _safe_int(goals_obj.get("saves") if "saves" in goals_obj else raw_stats.get("saves"))

    conceded_raw = (
        goals_obj.get("conceded")
        if "conceded" in goals_obj and goals_obj.get("conceded") is not None
        else raw_stats.get("goals_conceded")
    )
    if conceded_raw is None and team_conceded is not None:
        conceded_on_pitch = _safe_int(team_conceded)
    else:
        conceded_on_pitch = _safe_int(conceded_raw) if conceded_raw is not None else None

    key_passes = _safe_int(passes_obj.get("key") if "key" in passes_obj else raw_stats.get("key_passes"))
    passes_total = _safe_int(passes_obj.get("total") if "total" in passes_obj else raw_stats.get("passes_total"))
    passes_acc = _parse_optional_float(
        passes_obj.get("accuracy") if "accuracy" in passes_obj else raw_stats.get("passes_accuracy")
    )

    shots_on = _safe_int(shots_obj.get("on") if "on" in shots_obj else raw_stats.get("shots_on"))
    dribbles_succ = _safe_int(
        dribbles_obj.get("success") if "success" in dribbles_obj else raw_stats.get("dribbles_success")
    )

    if raw_stats.get("defensive_actions") is not None:
        defensive_actions = _safe_int(raw_stats.get("defensive_actions"))
    else:
        tackles_total = _safe_int(tackles_obj.get("total", raw_stats.get("tackles")))
        interceptions = _safe_int(tackles_obj.get("interceptions", raw_stats.get("interceptions")))
        blocks = _safe_int(tackles_obj.get("blocks", raw_stats.get("blocks")))
        defensive_actions = tackles_total + interceptions + blocks

    pen_won = _safe_int(penalty_obj.get("won", raw_stats.get("pen_won")))
    pen_missed = _safe_int(penalty_obj.get("missed", raw_stats.get("pen_missed")))
    pen_committed = _safe_int(
        penalty_obj.get("commited", penalty_obj.get("committed", raw_stats.get("pen_committed")))
    )
    pen_saved = _safe_int(penalty_obj.get("saved", raw_stats.get("pen_saved")))

    yellow_cards = _safe_int(cards_obj.get("yellow", raw_stats.get("yellow_cards")))
    yellowred_cards = _safe_int(cards_obj.get("yellowred", raw_stats.get("yellowred_cards")))
    red_cards = _safe_int(cards_obj.get("red", raw_stats.get("red_cards")))

    og_count = _safe_int(raw_stats.get("own_goals", own_goals))
    rating = _parse_optional_float(games_obj.get("rating") if has_nested else raw_stats.get("rating"))

    if raw_stats.get("clean_sheet") is not None:
        clean_sheet = bool(raw_stats.get("clean_sheet")) and minutes >= 60
    elif team_conceded is not None:
        clean_sheet = (_safe_int(team_conceded) == 0) and minutes >= 60
    # This runs when conceded on pitch is available.
    elif conceded_on_pitch is not None:
        clean_sheet = (conceded_on_pitch == 0) and minutes >= 60
    else:
        clean_sheet = False

    breakdown: dict[str, int] = {}

    # 1. Rules applying to every position
    appearance_pts = 2 if minutes >= 60 else 1
    breakdown["appearance"] = appearance_pts

    # This runs when assists is greater than 0.
    if assists > 0:
        breakdown["assists"] = assists * 3

    kp_pts = (key_passes // 2) * 2
    # This runs when kp pts is greater than 0.
    if kp_pts > 0:
        breakdown["key_passes"] = kp_pts

    # This runs when pen won is greater than 0.
    if pen_won > 0:
        breakdown["penalty_won"] = pen_won * 2
    # This runs when pen missed is greater than 0.
    if pen_missed > 0:
        breakdown["penalty_missed"] = -(pen_missed * 2)
    # This runs when pen committed is greater than 0.
    if pen_committed > 0:
        breakdown["penalty_conceded"] = -(pen_committed * 2)

    # A second yellow counts as -3 in total, not -4
    has_red = (red_cards >= 1) or (yellowred_cards >= 1)
    # This runs when has red.
    if has_red:
        breakdown["cards"] = -3 * max(1, red_cards, yellowred_cards)
    # This runs when yellow cards is greater than 0.
    elif yellow_cards > 0:
        breakdown["cards"] = -1 * yellow_cards

    # This runs when og count is greater than 0.
    if og_count > 0:
        breakdown["own_goals"] = -(og_count * 2)

    # This runs when rating is available.
    if rating is not None:
        # This runs when rating is at least 8.0.
        if rating >= 8.0:
            breakdown["rating"] = 5
        # This runs when rating is at least 7.0.
        elif rating >= 7.0:
            breakdown["rating"] = 3

    # 2. Position-specific rules
    if goals > 0:
        breakdown["goals"] = goals * GOAL_POINTS_BY_POS[pos]

    # This runs when clean sheet.
    if clean_sheet:
        cs_pts = CLEAN_SHEET_POINTS_BY_POS[pos]
        # This runs when cs pts is greater than 0.
        if cs_pts > 0:
            breakdown["clean_sheet"] = cs_pts

    # This runs when pos is included in ('def', 'gk') and conceded on pitch is available and (conceded on pitch is at least 2).
    if pos in ("DEF", "GK") and conceded_on_pitch is not None and conceded_on_pitch >= 2:
        breakdown["goals_conceded"] = -(conceded_on_pitch // 2)

    sot_pts_per_pair = SHOTS_ON_TARGET_POINTS_BY_POS[pos]
    # This runs when sot pts per pair is greater than 0 and shots on is at least 2.
    if sot_pts_per_pair > 0 and shots_on >= 2:
        breakdown["shots_on_target"] = (shots_on // 2) * sot_pts_per_pair

    # This runs when pos is included in ('att', 'mid', 'def') and dribbles succ is at least 3.
    if pos in ("ATT", "MID", "DEF") and dribbles_succ >= 3:
        breakdown["dribbles"] = (dribbles_succ // 3) * 2

    da_thresh = DA_THRESHOLD_BY_POS.get(pos)
    # This runs when da thresh is available and defensive actions is at least da thresh.
    if da_thresh is not None and defensive_actions >= da_thresh:
        breakdown["defensive_actions"] = 2

    # This runs when pos is included in ('mid', 'def') and passes total is at least 40 and (passes acc is available) and (passes acc is at least 85.0).
    if pos in ("MID", "DEF") and passes_total >= 40 and passes_acc is not None and passes_acc >= 85.0:
        breakdown["passing"] = 2

    # This runs when pos equals 'gk'.
    if pos == "GK":
        # This runs when saves is at least 3.
        if saves >= 3:
            breakdown["saves"] = (saves // 3) * 3
        # This runs when pen saved is greater than 0.
        if pen_saved > 0:
            breakdown["penalty_saved"] = pen_saved * 5

    total_points = sum(breakdown.values())

    # Concise stat summary for UI tooltip
    highlights: list[str] = [f"{minutes}'"]
    if goals > 0:
        highlights.append(f"{goals}G")
    # This runs when assists is greater than 0.
    if assists > 0:
        highlights.append(f"{assists}A")
    # This runs when clean sheet and clean sheet points by pos[pos] is greater than 0.
    if clean_sheet and CLEAN_SHEET_POINTS_BY_POS[pos] > 0:
        highlights.append("CS")
    # This runs when pos equals 'gk' and saves is greater than 0.
    if pos == "GK" and saves > 0:
        highlights.append(f"{saves} Sv")
    # This runs when pos equals 'gk' and pen saved is greater than 0.
    if pos == "GK" and pen_saved > 0:
        highlights.append(f"{pen_saved} PenSv")
    # This runs when key passes is at least 2.
    if key_passes >= 2:
        highlights.append(f"{key_passes} KP")
    # This runs when pos is included in ('att', 'mid') and shots on is at least 2.
    if pos in ("ATT", "MID") and shots_on >= 2:
        highlights.append(f"{shots_on} SoT")
    # This runs when da thresh is available and defensive actions is at least da thresh.
    if da_thresh is not None and defensive_actions >= da_thresh:
        highlights.append(f"{defensive_actions} DA")
    # This runs when has red.
    if has_red:
        highlights.append("RC")
    # This runs when yellow cards is greater than 0.
    elif yellow_cards > 0:
        highlights.append("YC")
    # This runs when og count is greater than 0.
    if og_count > 0:
        highlights.append("OG")
    # This runs when rating is available.
    if rating is not None:
        highlights.append(f"{rating:.1f}★")

    return {
        "points": int(total_points),
        "played": True,
        "minutes": minutes,
        "summary": " • ".join(highlights),
        "breakdown": breakdown,
    }


# Handles fetch fixture player stats cached.
def fetch_fixture_player_stats_cached(fixture_id: int | None, skip_network: bool = False) -> dict:
    """
    Fetch and cache `/fixtures/players` and `/fixtures/events` (for Own Goals) from API-Football.
    Returns `{"status": "ok"|"blocked"|"empty"|"error", "by_player_id": {...}, "by_name": {...}}`.
    """
    if not fixture_id:
        return {"status": "empty", "by_player_id": {}, "by_name": {}}

    cache_key = f"fixture_players_v1:{fixture_id}"
    cached = get_cached(cache_key)
    if isinstance(cached, dict) and "status" in cached:
        return cached

    # This runs when skip network.
    if skip_network:
        return {"status": "skipped", "by_player_id": {}, "by_name": {}}

    try:
        resp_players = requests.get(
            f"{BASE_URL}/fixtures/players",
            headers=HEADERS,
            params={"fixture": fixture_id},
            timeout=5,
        )
        resp_players.raise_for_status()
        payload_players = resp_players.json()
    except requests.RequestException:
        return {"status": "error", "by_player_id": {}, "by_name": {}}

    errors = payload_players.get("errors")
    # This runs when errors.
    if errors:
        err_str = str(errors).lower()
        if "plan" in err_str or "season" in err_str or "limit" in err_str or "requests" in err_str:
            blocked_res = {"status": "blocked", "by_player_id": {}, "by_name": {}}
            set_cached(cache_key, blocked_res)
            return blocked_res
        return {"status": "error", "by_player_id": {}, "by_name": {}}

    own_goals_by_pid: dict[str, int] = {}
    try:
        resp_events = requests.get(
            f"{BASE_URL}/fixtures/events",
            headers=HEADERS,
            params={"fixture": fixture_id},
            timeout=5,
        )
        # This runs when resp events.ok.
        if resp_events.ok:
            for ev in resp_events.json().get("response") or []:
                # This runs when (ev.get('detail') or '').strip().the normalized text() equals 'own goal'.
                if (ev.get("detail") or "").strip().lower() == "own goal":
                    ev_pid = (ev.get("player") or {}).get("id")
                    # This runs when ev pid is available.
                    if ev_pid is not None:
                        own_goals_by_pid[str(ev_pid)] = own_goals_by_pid.get(str(ev_pid), 0) + 1
    except requests.RequestException:
        pass

    by_player_id: dict[str, dict] = {}
    by_name: dict[str, dict] = {}
    for team_block in payload_players.get("response") or []:
        for p_entry in team_block.get("players") or []:
            p_info = p_entry.get("player") or {}
            stats_list = p_entry.get("statistics") or []
            if not stats_list:
                continue
            stat_0 = dict(stats_list[0])
            pid = p_info.get("id")
            # This runs when pid is available.
            if pid is not None:
                stat_0["own_goals"] = own_goals_by_pid.get(str(pid), 0)
                by_player_id[str(pid)] = stat_0
            pname = (p_info.get("name") or "").strip().lower()
            # This runs when pname.
            if pname:
                by_name[pname] = stat_0

    result = {
        "status": "ok" if (by_player_id or by_name) else "empty",
        "by_player_id": by_player_id,
        "by_name": by_name,
    }
    set_cached(cache_key, result)
    return result


# Handles generate deterministic match score.
def generate_deterministic_match_score(fixture_seed: str) -> tuple[int, int]:
    """Return a deterministic `(home_goals, away_goals)` scoreline for a completed fallback fixture."""
    idx = _det_int(f"score:{fixture_seed}") % len(_FALLBACK_SCORELINES)
    return _FALLBACK_SCORELINES[idx]


# Handles score deterministic player match.
def score_deterministic_player_match(
    player: dict,
    pos_code: str,
    fixture_seed: str,
    team_scored: int,
    team_conceded: int,
) -> dict:
    """
    Generate a deterministic, realistic match stat line for `player` consistent with
    `(team_scored, team_conceded)` and score it strictly with `calculate_match_fantasy_points`.
    """
    pos = normalize_pos_code(pos_code, player.get("position"))
    pid_key = f"{fixture_seed}:{player.get('id')}:{player.get('name')}"
    h1 = _det_int(f"m1:{pid_key}")
    h2 = _det_int(f"m2:{pid_key}")
    h3 = _det_int(f"m3:{pid_key}")

    proj_pts = float(player.get("proj_pts") or 185.0)
    # Star quality bonus factor in [0.0, 1.0]
    star_factor = max(0.0, min(1.0, (proj_pts - 165.0) / 85.0))

    # Minutes played: ~86% start & play 65-90', ~14% sub appearance 22-58'
    # This runs when h1 % 100 is less than 86.
    if (h1 % 100) < 86:
        minutes = 68 + (h1 % 23)  # 68..90
    else:
        minutes = 22 + (h1 % 37)  # 22..58

    goals = 0
    assists = 0
    if team_scored > 0:
        goal_roll = (h2 % 100) / 100.0
        assist_roll = ((h2 >> 8) % 100) / 100.0
        # This runs when pos equals 'att'.
        if pos == "ATT":
            g_prob = 0.28 + 0.20 * star_factor
            # This runs when the generated goal outcome is less than the goal probability.
            if goal_roll < g_prob:
                goals = 2 if (team_scored >= 2 and goal_roll < g_prob * 0.28) else 1
            if team_scored > goals and assist_roll < (0.18 + 0.12 * star_factor):
                assists = 1
        # This runs when pos equals 'mid'.
        elif pos == "MID":
            g_prob = 0.15 + 0.14 * star_factor
            # This runs when the generated goal outcome is less than the goal probability.
            if goal_roll < g_prob:
                goals = 1
            rem_goals = max(0, team_scored - goals)
            if rem_goals > 0 and assist_roll < (0.24 + 0.16 * star_factor):
                assists = 2 if (rem_goals >= 2 and assist_roll < 0.07) else 1
        # This runs when pos equals 'def'.
        elif pos == "DEF":
            if goal_roll < (0.06 + 0.05 * star_factor):
                goals = 1
            elif assist_roll < (0.11 + 0.08 * star_factor):
                assists = 1

    # This runs when pos equals 'att'.
    if pos == "ATT":
        shots_on = goals + ((h3 % 4) if (h3 % 10) < 7 else 0)
        key_passes = (h3 >> 4) % 4
        dribbles_success = ((h3 >> 7) % 5) + (1 if star_factor > 0.6 else 0)
        defensive_actions = 2 + ((h3 >> 10) % 11)
        passes_total = 18 + ((h3 >> 13) % 24)
        passes_accuracy = 76 + ((h3 >> 16) % 14)
        saves = 0
        pen_saved = 0
    # This runs when pos equals 'mid'.
    elif pos == "MID":
        shots_on = goals + ((h3 % 3) if (h3 % 10) < 6 else 0)
        key_passes = assists + ((h3 >> 4) % 4)
        dribbles_success = (h3 >> 7) % 5
        defensive_actions = 5 + ((h3 >> 10) % 8)  # 5..12 (10+ triggers +2 DA)
        passes_total = 34 + ((h3 >> 13) % 38)     # 34..71 (40+ eligible for passing bonus)
        passes_accuracy = 81 + ((h3 >> 16) % 13)  # 81..93%
        saves = 0
        pen_saved = 0
    # This runs when pos equals 'def'.
    elif pos == "DEF":
        shots_on = goals
        key_passes = assists + ((h3 >> 4) % 2)
        dribbles_success = (h3 >> 7) % 4
        defensive_actions = 5 + ((h3 >> 10) % 7)  # 5..11 (8+ triggers +2 DA)
        passes_total = 36 + ((h3 >> 13) % 36)     # 36..71
        passes_accuracy = 82 + ((h3 >> 16) % 12)  # 82..93%
        saves = 0
        pen_saved = 0
    else:  # GK
        shots_on = 0
        key_passes = 0
        dribbles_success = 0
        defensive_actions = 0
        passes_total = 22 + ((h3 >> 13) % 18)
        passes_accuracy = 74 + ((h3 >> 16) % 16)
        saves = 1 + (h3 % 6)  # 1..6 saves
        pen_saved = 1 if ((h2 >> 16) % 100) < 6 else 0

    card_roll = (h1 >> 12) % 100
    red_cards = 1 if card_roll == 0 else 0
    yellow_cards = 1 if (not red_cards and card_roll < 13) else 0

    pen_won = 1 if (pos in ("ATT", "MID") and team_scored > 0 and ((h1 >> 20) % 100) < 5) else 0
    pen_committed = 1 if (pos in ("DEF", "GK") and team_conceded > 0 and ((h1 >> 20) % 100) < 4) else 0

    # Compute realistic match rating consistent with events
    rating = 6.55 + (0.35 * star_factor) + (((h2 >> 20) % 7) - 3) * 0.08
    rating += goals * 0.85 + assists * 0.55
    if team_conceded == 0 and minutes >= 60 and pos in ("DEF", "GK", "MID"):
        rating += 0.35
    # This runs when pos equals 'gk'.
    if pos == "GK":
        rating += (saves // 3) * 0.25 + pen_saved * 0.9
    if pos in ("DEF", "GK") and team_conceded >= 2:
        rating -= 0.25 * (team_conceded // 2)
    # This runs when red cards.
    if red_cards:
        rating -= 1.2
    # This runs when yellow cards.
    elif yellow_cards:
        rating -= 0.15
    rating = round(max(5.5, min(9.5, rating)), 1)

    synthetic_stats = {
        "minutes": minutes,
        "goals": goals,
        "assists": assists,
        "key_passes": key_passes,
        "shots_on": shots_on,
        "dribbles_success": dribbles_success,
        "defensive_actions": defensive_actions,
        "passes_total": passes_total,
        "passes_accuracy": passes_accuracy,
        "saves": saves,
        "goals_conceded": team_conceded,
        "clean_sheet": (team_conceded == 0 and minutes >= 60),
        "pen_won": pen_won,
        "pen_missed": 0,
        "pen_committed": pen_committed,
        "pen_saved": pen_saved,
        "yellow_cards": yellow_cards,
        "red_cards": red_cards,
        "own_goals": 0,
        "rating": rating,
    }
    return calculate_match_fantasy_points(
        synthetic_stats,
        pos_code=pos,
        team_conceded=team_conceded,
    )
