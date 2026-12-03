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


def get_current_season() -> int:
    return date.today().year


def player_stats_cache_key(player_id: int | str, season: int | None = None) -> str:
    return f"player_stats_v2:{season or get_current_season()}:{player_id}"


def get_cached_player_statistics(player_id: int | str, cache: dict | None = None) -> list[dict] | None:
    current_season = get_current_season()
    cached = (cache if cache is not None else cache_load()).get(
        player_stats_cache_key(player_id, current_season)
    )
    if not isinstance(cached, dict) or cached.get("season") != current_season:
        return None
    stats = cached.get("statistics")
    return stats if isinstance(stats, list) else []


def format_contract_value(value: int | float | None) -> str:
    """Format a dollar contract valuation (in $100k increments) as e.g. '$14.3M'."""
    val = int(round(float(value if value is not None else MIN_PLAYER_CONTRACT_VALUE)))
    val = max(MIN_PLAYER_CONTRACT_VALUE, min(MAX_PLAYER_CONTRACT_VALUE, val))
    return f"${val / 1_000_000:.1f}M"


def _int_or_default(value, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _float_or_default(value, default: float = 6.0) -> float:
    if value is None:
        return default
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


def _str_or_default(value, default: str = "Midfielder") -> str:
    if value is None:
        return default
    cleaned = str(value).strip()
    return cleaned if cleaned else default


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


def calculate_player_raw_score(statistics: list[dict] | None) -> float:
    """
    Stage 1: Compute Raw Score (S_i) strictly per `fantasy_contract_valuation_specification.md`.
    If `statistics[]` is empty, S_i = 0.
    """
    stat = select_primary_statistics_entry(statistics)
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

    if pos == "Attacker":
        P_pos = 4.5 * G + 3.0 * A + 0.25 * KP
    elif pos == "Midfielder":
        P_pos = 5.0 * G + 3.5 * A + 0.30 * KP + 0.20 * TK
    elif pos == "Defender":
        P_pos = 6.0 * G + 4.0 * A + 0.45 * TK + 0.45 * INT - 0.25 * GC
    elif pos == "Goalkeeper":
        P_pos = 0.80 * SV + 10.0 * G + 5.0 * A - 0.35 * GC
    else:
        P_pos = 4.5 * G + 3.0 * A

    D = 0.30 * YC + 1.50 * RC
    F_M = 0.20 + 0.80 * min(M / 2000.0, 1.0)
    S_i = max((B_R + P_pos - D) * F_M, 0.0)
    return float(S_i)


def compute_contract_value_from_bounds(s_i: float, s_min: float, s_max: float) -> int:
    """
    Stage 2: Compute Contract Value (V_i) given S_i and pool bounds (S_min, S_max).
    Enforces $1,000,000 <= V_i <= $100,000,000 in $100,000 increments.
    """
    if s_max > s_min:
        n_i = (s_i - s_min) / (s_max - s_min)
        # Clamp N_i >= 0 so external out-of-pool players with S_i < S_min do not square negative values
        if n_i < 0.0:
            n_i = 0.0
    else:
        n_i = 0.0

    v_raw = 1_000_000.0 + 99_000_000.0 * (n_i ** 2.0)
    rounded = int(round(v_raw / PLAYER_CONTRACT_STEP)) * PLAYER_CONTRACT_STEP
    v_i = min(MAX_PLAYER_CONTRACT_VALUE, max(MIN_PLAYER_CONTRACT_VALUE, rounded))
    return int(v_i)


def _canonical_api_position(player: dict) -> str:
    raw_pos = str(player.get("position") or player.get("pos_code") or "").strip()
    upper = raw_pos.upper()
    if upper in {"ATT", "ATTACKER"}:
        return "Attacker"
    if upper in {"MID", "MIDFIELDER"}:
        return "Midfielder"
    if upper in {"DEF", "DEFENDER"}:
        return "Defender"
    if upper in {"GK", "GOALKEEPER"}:
        return "Goalkeeper"
    lower = raw_pos.lower()
    for key, (pos_full, _) in POSITION_CODE_MAP.items():
        if key in lower:
            return pos_full
    return "Midfielder"


def _find_curated_player(player_id: int | None) -> dict | None:
    if player_id is None:
        return None
    for plist in CURATED_LEAGUE_PLAYERS.values():
        for cp in plist:
            if cp.get("id") == player_id:
                return cp
    return None


def build_fallback_statistics(player: dict) -> list[dict]:
    """
    Build deterministic, realistic API-Football `/players`-shaped `statistics[]`
    for curated, synthetic depth, or offline scouted players missing cached API stats.
    """
    pid_raw = player.get("id")
    pid_int = _int_or_default(pid_raw, 0)
    curated = _find_curated_player(pid_int) if pid_int else None

    pos = _canonical_api_position(player if player.get("position") or player.get("pos_code") else (curated or {}))
    seed_str = f"contract_fallback_v1:{pid_raw}:{player.get('name') or ''}:{pos}"
    h = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:12], 16)

    raw_proj = player.get("proj_pts") or (curated.get("proj_pts") if curated else None)
    is_synthetic = bool(player.get("is_synthetic"))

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

    if pos == "Attacker":
        goals = int(round((q ** 1.55) * 27 + ((h >> 20) % 3)))
        assists = int(round((q ** 1.35) * 11 + ((h >> 23) % 2)))
        key_passes = int(round(6 + (q ** 1.25) * 52 + ((h >> 26) % 6)))
        tackles = int(round(4 + q * 14))
    elif pos == "Midfielder":
        goals = int(round((q ** 1.65) * 16 + ((h >> 20) % 2)))
        assists = int(round((q ** 1.35) * 13 + ((h >> 23) % 2)))
        key_passes = int(round(10 + (q ** 1.25) * 62 + ((h >> 26) % 7)))
        tackles = int(round(14 + q * 48 + ((h >> 29) % 8)))
        interceptions = int(round(8 + q * 26))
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


def fetch_player_statistics_by_id_cached(
    player_id: int | str | None,
    allow_network: bool = True,
    force_refresh: bool = False,
) -> tuple[list[dict] | None, bool]:
    """
    Retrieve current-season API-Football `/players` `statistics[]` for `player_id`.
    Returns `(statistics_list_or_none, rate_limited_bool)`.
    """
    pid = _int_or_default(player_id, 0)
    if pid <= 0 or pid >= 1_000_000:
        return None, False

    season = get_current_season()
    cache_key = player_stats_cache_key(pid, season)
    if not force_refresh:
        cached_stats = get_cached_player_statistics(pid)
        if cached_stats is not None:
            return cached_stats, False

    if not allow_network:
        return None, False

    try:
        resp = requests.get(
            f"{BASE_URL}/players",
            headers=HEADERS,
            params={"id": pid, "season": season},
            timeout=6,
        )
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException:
        return None, False

    errors = payload.get("errors")
    if errors:
        err_text = str(errors).lower()
        if "ratelimit" in err_text or "too many requests" in err_text or "limit" in err_text:
            return None, True
        return None, False

    entries = payload.get("response") or []
    stats = []
    if entries and isinstance(entries[0], dict):
        response_stats = entries[0].get("statistics")
        if isinstance(response_stats, list):
            stats = response_stats

    set_cached(cache_key, {"season": season, "statistics": stats})
    return stats, False


def make_league_pool_key(league_ids: list[str] | set[str] | None) -> str:
    cleaned = sorted({str(lid).strip() for lid in (league_ids or []) if str(lid).strip()})
    return ",".join(cleaned) if cleaned else "default"


def evaluate_and_cache_pool_contracts(
    players: list[dict],
    league_ids: list[str] | None = None,
    force_recompute: bool = False,
) -> list[dict]:
    """
    Compute Stage 1 (S_i) for the entire batch P first, then Stage 2 (S_min, S_max, N_i, V_i),
    cache the resulting `{player_id: V_i}` mapping, and return enriched player dicts.
    """
    if not players:
        return []

    league_set_key = make_league_pool_key(
        league_ids or [str(p.get("league_id") or "") for p in players if isinstance(p, dict)]
    )
    ordered_pids = [str(p.get("id")) for p in players if isinstance(p, dict) and p.get("id") is not None]
    pool_hash = hashlib.sha256(",".join(sorted(ordered_pids)).encode("utf-8")).hexdigest()[:12]
    season = get_current_season()
    values_cache_key = f"contract_values_v{CONTRACT_VALUATION_VERSION}:{season}:{league_set_key}:{pool_hash}"
    bounds_cache_key = f"contract_pool_bounds_v{CONTRACT_VALUATION_VERSION}:{season}:{league_set_key}"

    cache = cache_load()
    cached_mapping = cache.get(values_cache_key) if not force_recompute else None

    if (
        isinstance(cached_mapping, dict)
        and cached_mapping
        and all(pid in cached_mapping for pid in ordered_pids)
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

    # Stage 1: Must compute S_i for the full batch P BEFORE evaluating S_min and S_max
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


def resolve_players_batch_contracts(
    players: list[dict],
    league_ids: list[str] | None = None,
    max_network_lookups: int = 0,
) -> list[dict]:
    """
    Resolve `(contract_value, contract_label)` for a list of scouted/recruited players
    (e.g. from `/players` search or post-draft signing) using the active league pool's
    cached `{player_id: V_i}` map and `(S_min, S_max)` bounds, caching any new `{player_id: V_i}` entries.
    """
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
            if k.startswith(f"contract_pool_bounds_v{CONTRACT_VALUATION_VERSION}:{season}:") and isinstance(v, dict):
                bounds_entry = v
                bounds_cache_key = k
                break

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

        if pid_str and pid_str in pool_values:
            v_i = int(pool_values[pid_str])
        elif pid_str and not league_ids and pid_str in global_map:
            v_i = int(global_map[pid_str])
        else:
            stats = item.get("statistics") if isinstance(item.get("statistics"), list) else None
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
                if hit_limit:
                    rate_limited = True
                elif fetched_stats is not None:
                    # Reload cache reference since fetch_player_statistics_by_id_cached persisted stats
                    cache[player_stats_cache_key(pid_int, season)] = {
                        "season": season,
                        "statistics": fetched_stats,
                    }
                    stats = fetched_stats

            if not stats:
                # If API returned empty stats and player is curated or uncached profile, use fallback if not an explicit empty API stat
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

    if cache_dirty:
        cache[bounds_cache_key] = {
            "s_min": s_min,
            "s_max": s_max,
            "values": pool_values,
        }
        cache[global_cache_key] = global_map
        cache_save(cache)

    return resolved
