# Handles player contract valuation.
import hashlib
from datetime import date
import requests

from config import BASE_URL, HEADERS
from constants import (
    CURATED_LEAGUE_PLAYERS,
    MAX_PLAYER_CONTRACT_VALUE,
    MIN_PLAYER_CONTRACT_VALUE,
    PLAYER_CONTRACT_STEP,
    POSITION_CODE_MAP,
)
from services.cache_service import cache_load, cache_save, get_cached, set_cached

CONTRACT_VALUATION_VERSION = 2

# Reference bounds used only when scouting before any league pool has been initialized
_DEFAULT_REFERENCE_S_MIN = 2.0
_DEFAULT_REFERENCE_S_MAX = 205.0


# Handles get current season.
def get_current_season() -> int:
    return date.today().year


# Handles player stats cache key.
def player_stats_cache_key(player_id: int | str, season: int | None = None) -> str:
    return f"player_stats_v2:{season or get_current_season()}:{player_id}"


# Handles get cached player statistics.
def get_cached_player_statistics(player_id: int | str, cache: dict | None = None) -> list[dict] | None:
    current_season = get_current_season()
    cached = (cache if cache is not None else cache_load()).get(
        player_stats_cache_key(player_id, current_season)
    )
    if not isinstance(cached, dict) or cached.get("season") != current_season:
        return None
    stats = cached.get("statistics")
    return stats if isinstance(stats, list) else []


# Handles format contract value.
def format_contract_value(value: int | float | None) -> str:
    """Format a dollar contract valuation (in $100k increments) as e.g. '$14.3M'."""
    val = int(round(float(value if value is not None else MIN_PLAYER_CONTRACT_VALUE)))
    val = max(MIN_PLAYER_CONTRACT_VALUE, min(MAX_PLAYER_CONTRACT_VALUE, val))
    return f"${val / 1_000_000:.1f}M"


# Handles int or default.
def _int_or_default(value, default: int = 0) -> int:
    # This runs when value is missing or empty.
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


# Handles float or default.
def _float_or_default(value, default: float = 6.0) -> float:
    # This runs when value is missing.
    if value is None:
        return default
    # This runs when value has the expected str format.
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return default
        try:
            return float(cleaned)
        except ValueError:
            return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


# Handles str or default.
def _str_or_default(value, default: str = "Midfielder") -> str:
    # This runs when value is missing.
    if value is None:
        return default
    cleaned = str(value).strip()
    return cleaned if cleaned else default


# Handles select primary statistics entry.
def select_primary_statistics_entry(statistics: list[dict] | None) -> dict | None:
    """
    Section 1: Select the entry in `statistics[]` with the maximum `games.minutes`.
    Returns None if `statistics` is empty or has no valid dict entries.
    """
    if not isinstance(statistics, list) or len(statistics) == 0:
        return None
    valid_entries = [entry for entry in statistics if isinstance(entry, dict)]
    if not valid_entries:
        return None
    return max(
        valid_entries,
        key=lambda st: _int_or_default(
            (st.get("games") if isinstance(st.get("games"), dict) else {}).get("minutes"),
            0,
        ),
    )


# Handles calculate player raw score.
def calculate_player_raw_score(statistics: list[dict] | None) -> float:
    """
    Stage 1: Compute Raw Score (S_i) strictly per `fantasy_contract_valuation_specification.md`.
    If `statistics[]` is empty, S_i = 0.
    """
    stat = select_primary_statistics_entry(statistics)
    # This runs when a statistic is missing.
    if stat is None:
        return 0.0

    games = stat.get("games") if isinstance(stat.get("games"), dict) else {}
    goals = stat.get("goals") if isinstance(stat.get("goals"), dict) else {}
    passes = stat.get("passes") if isinstance(stat.get("passes"), dict) else {}
    tackles = stat.get("tackles") if isinstance(stat.get("tackles"), dict) else {}
    cards = stat.get("cards") if isinstance(stat.get("cards"), dict) else {}

    pos = _str_or_default(games.get("position"), "Midfielder")
    M = _int_or_default(games.get("minutes"), 0)
    R = _float_or_default(games.get("rating"), 6.0)
    G = _int_or_default(goals.get("total"), 0)
    A = _int_or_default(goals.get("assists"), 0)
    SV = _int_or_default(goals.get("saves"), 0)
    GC = _int_or_default(goals.get("conceded"), 0)
    KP = _int_or_default(passes.get("key"), 0)
    TK = _int_or_default(tackles.get("total"), 0)
    INT = _int_or_default(tackles.get("interceptions"), 0)
    YC = _int_or_default(cards.get("yellow"), 0)
    RC = _int_or_default(cards.get("red"), 0)

    B_R = 12.0 * max(R - 5.5, 0.0)

    # This runs when pos equals 'attacker'.
    if pos == "Attacker":
        P_pos = 4.5 * G + 3.0 * A + 0.25 * KP
    # This runs when pos equals 'midfielder'.
    elif pos == "Midfielder":
        P_pos = 5.0 * G + 3.5 * A + 0.30 * KP + 0.20 * TK
    # This runs when pos equals 'defender'.
    elif pos == "Defender":
        P_pos = 6.0 * G + 4.0 * A + 0.45 * TK + 0.45 * INT - 0.25 * GC
    # This runs when pos equals 'goalkeeper'.
    elif pos == "Goalkeeper":
        P_pos = 0.80 * SV + 10.0 * G + 5.0 * A - 0.35 * GC
    else:
        P_pos = 4.5 * G + 3.0 * A

    D = 0.30 * YC + 1.50 * RC
    F_M = 0.20 + 0.80 * min(M / 2000.0, 1.0)
    S_i = max((B_R + P_pos - D) * F_M, 0.0)
    return float(S_i)


# Handles compute contract value from bounds.
def compute_contract_value_from_bounds(s_i: float, s_min: float, s_max: float) -> int:

    # This runs when the maximum score is greater than the minimum score.
    if s_max > s_min:
        n_i = (s_i - s_min) / (s_max - s_min)
        # Clamp N_i >= 0 so external out-of-pool players with S_i < S_min do not square negative values
        # This runs when a normalized score is less than 0.0.
        if n_i < 0.0:
            n_i = 0.0
    else:
        n_i = 0.0

    v_raw = 1_000_000.0 + 99_000_000.0 * (n_i ** 2.0)
    rounded = int(round(v_raw / PLAYER_CONTRACT_STEP)) * PLAYER_CONTRACT_STEP
    v_i = min(MAX_PLAYER_CONTRACT_VALUE, max(MIN_PLAYER_CONTRACT_VALUE, rounded))
    return int(v_i)


# converts a player’s position data into one of four labels
def _api_position_to_label(player: dict) -> str:
    raw_position = str(player.get("position") or player.get("pos_code") or "").strip()
    upper_raw_position = raw_position.upper()
    # This runs when upper_raw_position is included in {'att', 'attacker'}.
    if upper_raw_position in {"ATT", "ATTACKER"}:
        return "Attacker"
    # This runs when upper_raw_position is included in {'mid', 'midfielder'}.
    if upper_raw_position in {"MID", "MIDFIELDER"}:
        return "Midfielder"
    # This runs when upper_raw_position is included in {'def', 'defender'}.
    if upper_raw_position in {"DEF", "DEFENDER"}:
        return "Defender"
    # This runs when upper_raw_position is included in {'gk', 'goalkeeper'}.
    if upper_raw_position in {"GK", "GOALKEEPER"}:
        return "Goalkeeper"
    lower = raw_position.lower()
    for key, (pos_full, _) in POSITION_CODE_MAP.items():
        # This runs when a key is included in the normalized text.
        if key in lower:
            return pos_full
    return "Midfielder"


# Handles find curated player.
def _find_curated_player(player_id: int | None) -> dict | None:
    # This runs when player id is missing.
    if player_id is None:
        return None
    for player_list in CURATED_LEAGUE_PLAYERS.values():
        for cp in player_list:
            # This runs when cp.get('id') equals player id.
            if cp.get("id") == player_id:
                return cp
    return None


# Handles build fallback statistics.
def build_fallback_statistics(player: dict) -> list[dict]:

    p_id_raw = player.get("id")
    p_id_int = _int_or_default(p_id_raw, 0)
    curated_player = _find_curated_player(p_id_int) if p_id_int else None

    pos = _api_position_to_label(player if player.get("position") or player.get("pos_code") else (curated_player or {}))
    seed_str = f"contract_fallback_v1:{p_id_raw}:{player.get('name') or ''}:{pos}"
    h = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:12], 16)

    raw_proj = player.get("proj_pts") or (curated_player.get("proj_pts") if curated_player else None)
    is_synthetic = bool(player.get("is_synthetic"))

    # This runs when raw proj is available.
    if raw_proj is not None:
        proj_pts = float(raw_proj)
    else:
        # Uncurated profile from search without API stats: moderate rotation/starter baseline
        proj_pts = 168.0 + (h % 25) * 1.1

    # Position-calibrated quality factor q in [0.0, 1.0]
    pos_ranges = {
        "Attacker": (145.0, 262.0),
        "Midfielder": (145.0, 246.0),
        "Defender": (142.0, 200.0),
        "Goalkeeper": (140.0, 186.0),
    }
    low_pt, high_pt = pos_ranges.get(pos, (145.0, 245.0))
    q = max(0.0, min(1.0, (proj_pts - low_pt) / max(1.0, high_pt - low_pt)))

    # This runs when is synthetic.
    if is_synthetic:
        # Depth squad fillers play rotation/bench minutes
        q = min(q, 0.52)
        minutes = int(280 + q * 1650 + (h % 180))
    else:
        minutes = int(520 + (q ** 0.85) * 2550 + (h % 160))

    jitter = (((h >> 8) % 9) - 4) * 0.02
    rating = round(max(6.05, min(8.15, 6.28 + (q ** 1.15) * 1.52 + jitter)), 2)

    yc = int(((h >> 12) % 5) + (2 if pos in ("Defender", "Midfielder") and q > 0.35 else 0))
    rc = 1 if ((h >> 18) % 45 == 0) else 0

    goals = 0
    assists = 0
    saves = 0
    conceded = 0
    key_passes = 0
    tackles = 0
    interceptions = 0

    # This runs when pos equals 'attacker'.
    if pos == "Attacker":
        goals = int(round((q ** 1.55) * 27 + ((h >> 20) % 3)))
        assists = int(round((q ** 1.35) * 11 + ((h >> 23) % 2)))
        key_passes = int(round(6 + (q ** 1.25) * 52 + ((h >> 26) % 6)))
        tackles = int(round(4 + q * 14))
    # This runs when pos equals 'midfielder'.
    elif pos == "Midfielder":
        goals = int(round((q ** 1.65) * 16 + ((h >> 20) % 2)))
        assists = int(round((q ** 1.35) * 13 + ((h >> 23) % 2)))
        key_passes = int(round(10 + (q ** 1.25) * 62 + ((h >> 26) % 7)))
        tackles = int(round(14 + q * 48 + ((h >> 29) % 8)))
        interceptions = int(round(8 + q * 26))
    # This runs when pos equals 'defender'.
    elif pos == "Defender":
        goals = int(round((q ** 1.8) * 5 + ((h >> 20) % 2 if q > 0.5 else 0)))
        assists = int(round((q ** 1.6) * 7 + ((h >> 23) % 2 if q > 0.45 else 0)))
        key_passes = int(round(4 + q * 26))
        tackles = int(round(16 + (q ** 1.15) * 52 + ((h >> 26) % 7)))
        interceptions = int(round(12 + (q ** 1.15) * 42 + ((h >> 29) % 6)))
        conceded = int(round(max(14, (minutes / 90.0) * (1.42 - 0.58 * q))))
    else:  # Goalkeeper
        saves = int(round(18 + (q ** 1.1) * 92 + ((h >> 20) % 9)))
        assists = 1 if (q > 0.78 and (h >> 24) % 3 == 0) else 0
        conceded = int(round(max(12, (minutes / 90.0) * (1.45 - 0.62 * q))))

    return [
        {
            "games": {
                "minutes": minutes,
                "position": pos,
                "rating": f"{rating:.2f}",
            },
            "goals": {
                "total": goals,
                "assists": assists,
                "saves": saves,
                "conceded": conceded,
            },
            "passes": {
                "key": key_passes,
            },
            "tackles": {
                "total": tackles,
                "interceptions": interceptions,
            },
            "cards": {
                "yellow": yc,
                "red": rc,
            },
        }
    ]


# Handles fetch player statistics by id cached.
def fetch_player_statistics_by_id_cached(
    player_id: int | str | None,
    allow_network: bool = True,
    force_refresh: bool = False,
) -> tuple[list[dict] | None, bool]:

    p_id = _int_or_default(player_id, 0)

    # This runs when p_id is at most 0 or p_id is at least 1000000.
    if p_id <= 0 or p_id >= 1_000_000:
        return None, False

    season = get_current_season()
    cache_key = player_stats_cache_key(p_id, season)
    if not force_refresh:
        cached_stats = get_cached_player_statistics(p_id)
        # This runs when cached stats is available.
        if cached_stats is not None:
            return cached_stats, False

    if not allow_network:
        return None, False

    try:
        resp = requests.get(
            f"{BASE_URL}/players",
            headers=HEADERS,
            params={"id": p_id, "season": season},
            timeout=6,
        )
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException:
        return None, False

    errors = payload.get("errors")
    # This runs when errors.
    if errors:
        err_text = str(errors).lower()
        # This runs when 'ratelimit' is included in err text or 'too many requests' is included in err text or 'limit' is included in err text.
        if "ratelimit" in err_text or "too many requests" in err_text or "limit" in err_text:
            return None, True
        return None, False

    entries = payload.get("response") or []
    stats = []
    # This runs when matching the league matching league entries and matching the league matching league entries[0] has the expected dict format.
    if entries and isinstance(entries[0], dict):
        response_stats = entries[0].get("statistics")
        # This runs when response stats has the expected list format.
        if isinstance(response_stats, list):
            stats = response_stats

    set_cached(cache_key, {"season": season, "statistics": stats})
    return stats, False


# Creates a league pool key
def make_league_pool_key(league_ids: list[str] | set[str] | None) -> str:
    cleaned = sorted({str(lid).strip() for lid in (league_ids or []) if str(lid).strip()})
    return ",".join(cleaned) if cleaned else "default"


# Handles evaluate and cache pool contracts.
def evaluate_and_cache_pool_contracts(
    players: list[dict],
    league_ids: list[str] | None = None,
    force_recompute: bool = False,
) -> list[dict]:
    if not players:
        return []

    league_set_key = make_league_pool_key(
        league_ids or [str(p.get("league_id") or "") for p in players if isinstance(p, dict)]
    )
    ordered_p_ids = [str(p.get("id")) for p in players if isinstance(p, dict) and p.get("id") is not None]
    pool_hash = hashlib.sha256(",".join(sorted(ordered_p_ids)).encode("utf-8")).hexdigest()[:12]
    season = get_current_season()
    values_cache_key = f"contract_values_v{CONTRACT_VALUATION_VERSION}:{season}:{league_set_key}:{pool_hash}"
    bounds_cache_key = f"contract_pool_bounds_v{CONTRACT_VALUATION_VERSION}:{season}:{league_set_key}"

    cache = cache_load()
    cached_mapping = cache.get(values_cache_key) if not force_recompute else None

    # This runs when cached mapping has the expected dict format and cached mapping and all players in ordered player id.
    if (
        isinstance(cached_mapping, dict)
        and cached_mapping
        and all(p_id in cached_mapping for p_id in ordered_p_ids)
    ):
        enriched_cached: list[dict] = []
        for p in players:
            if not isinstance(p, dict):
                continue
            item = dict(p)
            pid_str = str(item.get("id"))
            v_i = int(cached_mapping.get(pid_str, MIN_PLAYER_CONTRACT_VALUE))
            item["contract_value"] = v_i
            item["contract_label"] = format_contract_value(v_i)
            enriched_cached.append(item)
        return enriched_cached

    # Must compute S_i for the full batch P before evaluating S_min and S_max
    raw_scores_by_idx: list[float] = []
    valid_players: list[dict] = []

    for p in players:
        if not isinstance(p, dict):
            continue
        item = dict(p)
        stats = item.get("statistics")
        if not isinstance(stats, list):
            pid_int = _int_or_default(item.get("id"), 0)
            cached_stats = get_cached_player_statistics(pid_int, cache) if pid_int > 0 else None
            # This runs when cached stats.
            if cached_stats:
                stats = cached_stats
            else:
                stats = build_fallback_statistics(item)

        s_i = calculate_player_raw_score(stats)
        item["raw_valuation_score"] = round(s_i, 4)
        valid_players.append(item)
        raw_scores_by_idx.append(s_i)

    if not valid_players:
        return []

    # Stage 2: Evaluate S_min and S_max across the entire player pool P
    s_min = min(raw_scores_by_idx)
    s_max = max(raw_scores_by_idx)

    contract_map: dict[str, int] = {}
    enriched_players: list[dict] = []

    for item, s_i in zip(valid_players, raw_scores_by_idx):
        v_i = compute_contract_value_from_bounds(s_i, s_min, s_max)
        pid_str = str(item.get("id"))
        contract_map[pid_str] = v_i
        # Strip bulky raw statistics list from transient payload dicts if present
        item.pop("statistics", None)
        item["contract_value"] = v_i
        item["contract_label"] = format_contract_value(v_i)
        enriched_players.append(item)

    # Persist `{player_id: V_i}` mapping and pool normalization bounds in cache
    cache[values_cache_key] = contract_map
    existing_bounds = cache.get(bounds_cache_key)
    merged_values = dict(existing_bounds.get("values") if isinstance(existing_bounds, dict) and isinstance(existing_bounds.get("values"), dict) else {})
    merged_values.update(contract_map)
    cache[bounds_cache_key] = {
        "s_min": s_min,
        "s_max": s_max,
        "values": merged_values,
    }
    # Also update global lookup index `{player_id: V_i}` for fast scouting fallback
    global_cache_key = f"contract_values_global_v{season}"
    global_map = dict(cache.get(global_cache_key) if isinstance(cache.get(global_cache_key), dict) else {})
    global_map.update(contract_map)
    cache[global_cache_key] = global_map
    cache_save(cache)

    return enriched_players


# Handles resolve players batch contracts.
def resolve_players_batch_contracts(
    players: list[dict],
    league_ids: list[str] | None = None,
    max_network_lookups: int = 0,
) -> list[dict]:
    if not players:
        return []

    cache = cache_load()
    league_set_key = make_league_pool_key(league_ids)
    season = get_current_season()
    bounds_cache_key = f"contract_pool_bounds_v{CONTRACT_VALUATION_VERSION}:{season}:{league_set_key}"
    bounds_entry = cache.get(bounds_cache_key)

    if not isinstance(bounds_entry, dict):
        # Fall back to any cached league pool bounds if active league bounds aren't built yet
        for k, v in cache.items():
            # This runs when a cache key and a cached data value has the expected dict format.
            if k.startswith(f"contract_pool_bounds_v{CONTRACT_VALUATION_VERSION}:{season}:") and isinstance(v, dict):
                bounds_entry = v
                bounds_cache_key = k
                break

    # This runs when cached data valuation bounds has the expected dict format.
    if isinstance(bounds_entry, dict):
        s_min = float(bounds_entry.get("s_min", _DEFAULT_REFERENCE_S_MIN))
        s_max = float(bounds_entry.get("s_max", _DEFAULT_REFERENCE_S_MAX))
        pool_values = dict(bounds_entry.get("values") if isinstance(bounds_entry.get("values"), dict) else {})
    else:
        s_min = _DEFAULT_REFERENCE_S_MIN
        s_max = _DEFAULT_REFERENCE_S_MAX
        pool_values = {}

    global_cache_key = f"contract_values_global_v{season}"
    global_map = dict(cache.get(global_cache_key) if isinstance(cache.get(global_cache_key), dict) else {})

    network_used = 0
    rate_limited = False
    cache_dirty = False
    resolved: list[dict] = []

    for p in players:
        if not isinstance(p, dict):
            continue
        item = dict(p)
        pid_int = _int_or_default(item.get("id"), 0)
        pid_str = str(pid_int) if pid_int > 0 else str(item.get("id") or "")

        # is included in valued player records.
        if pid_str and pid_str in pool_values:
            v_i = int(pool_values[pid_str])
        elif pid_str and not league_ids and pid_str in global_map:
            v_i = int(global_map[pid_str])
        else:
            stats = item.get("statistics") if isinstance(item.get("statistics"), list) else None
            # This runs when the player statistics is missing and the numeric the player identifier is greater than 0.
            if stats is None and pid_int > 0:
                stats = get_cached_player_statistics(pid_int, cache)

            if (
                stats is None
                and pid_int > 0
                and not item.get("is_synthetic")
                and not rate_limited
                and network_used < max_network_lookups
            ):
                fetched_stats, hit_limit = fetch_player_statistics_by_id_cached(pid_int, allow_network=True)
                network_used += 1
                # This runs when the lookup limit.
                if hit_limit:
                    rate_limited = True
                # This runs when fetched stats is available.
                elif fetched_stats is not None:
                    # Reload cache reference since fetch_player_statistics_by_id_cached persisted stats
                    cache[player_stats_cache_key(pid_int, season)] = {
                        "season": season,
                        "statistics": fetched_stats,
                    }
                    stats = fetched_stats

            if not stats:
                # If API returned empty stats and player is curated or uncached profile,
                # use fallback if not an explicit empty API stat

                # This runs when player statistics is missing or empty.
                if stats is None or _find_curated_player(pid_int) is not None:
                    stats = build_fallback_statistics(item)

            s_i = calculate_player_raw_score(stats)
            v_i = compute_contract_value_from_bounds(s_i, s_min, s_max)
            if pid_str:
                pool_values[pid_str] = v_i
                global_map[pid_str] = v_i
                cache_dirty = True

        item.pop("statistics", None)
        item["contract_value"] = v_i
        item["contract_label"] = format_contract_value(v_i)
        resolved.append(item)

    # This runs when cached data needs to be saved.
    if cache_dirty:
        cache[bounds_cache_key] = {
            "s_min": s_min,
            "s_max": s_max,
            "values": pool_values,
        }
        cache[global_cache_key] = global_map
        cache_save(cache)

    return resolved
