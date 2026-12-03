# Handles football data retrieval and match context.
from datetime import date, datetime, timedelta
import hashlib
import re
import unicodedata
import requests

from config import BASE_URL, HEADERS
from constants import (
    CURATED_LEAGUE_PLAYERS,
    FALLBACK_FIRST_DIVISION_LEAGUES,
    FIRST_DIVISION_LEAGUE_IDS_BY_COUNTRY,
    MIN_PLAYER_CONTRACT_VALUE,
    MULTI_COUNTRY_NAMES,
    POSITION_CODE_MAP,
)
from services.cache_service import cache_load, cache_save, get_cached, set_cached
from services.contract_service import (
    CONTRACT_VALUATION_VERSION,
    evaluate_and_cache_pool_contracts,
    fetch_player_statistics_by_id_cached,
    format_contract_value,
    get_current_season,
    make_league_pool_key,
    player_stats_cache_key,
    resolve_players_batch_contracts,
    select_primary_statistics_entry,
)
from services.league_service import normalize_chosen_leagues
from services.scoring_service import (
    calculate_match_fantasy_points,
    fetch_fixture_player_stats_cached,
    generate_deterministic_match_score,
    normalize_pos_code,
    score_deterministic_player_match,
)


# Handles league sort key.
def _league_sort_key(league: dict) -> tuple[str, str]:
    # Handles norm.
    def _norm(val: str) -> str:
        return unicodedata.normalize("NFKD", val or "").encode("ascii", "ignore").decode("ascii").lower()
    return (_norm(league.get("name", "")), _norm(league.get("country", "")))


# Handles get first division leagues.
def get_first_division_leagues() -> list[dict]:
    cache_key = "leagues:first_division_single_country_v1"
    cached_leagues = get_cached(cache_key)
    # This runs when cached data leagues has the expected list format and cached data leagues.
    if isinstance(cached_leagues, list) and cached_leagues:
        return sorted(cached_leagues, key=_league_sort_key)

    try:
        response = requests.get(
            f"{BASE_URL}/leagues",
            headers=HEADERS,
            params={"type": "league"},
            timeout=15,
        )
        response.raise_for_status()
        raw_entries = response.json().get("response", [])
    except requests.RequestException:
        return sorted(FALLBACK_FIRST_DIVISION_LEAGUES, key=_league_sort_key)

    by_country: dict[str, list[dict]] = {}
    for entry in raw_entries:
        league = entry.get("league") or {}
        country = entry.get("country") or {}
        country_name = (country.get("name") or "").strip()
        country_code = country.get("code")

        if (league.get("type") or "").lower() != "league":
            continue
        # Exclude multi-country / international competitions
        if not country_name or not country_code or country_name.lower() in MULTI_COUNTRY_NAMES:
            continue

        by_country.setdefault(country_name, []).append(entry)

    first_division_leagues = []
    for country_name, entries in by_country.items():
        chosen_entry = None
        target_id = FIRST_DIVISION_LEAGUE_IDS_BY_COUNTRY.get(country_name)
        # This runs when target id is available.
        if target_id is not None:
            chosen_entry = next(
                (e for e in entries if (e.get("league") or {}).get("id") == target_id),
                None,
            )
        # This runs when the selected league is missing and the number of matching the league matching league entries equals 1.
        if chosen_entry is None and len(entries) == 1:
            chosen_entry = entries[0]
        # This runs when the selected league is missing and the matching league entries.
        if chosen_entry is None and entries:
            chosen_entry = min(entries, key=lambda e: (e.get("league") or {}).get("id", 999999))

        # This runs when the selected league is available.
        if chosen_entry is not None:
            l_info = chosen_entry.get("league") or {}
            l_name = (l_info.get("name") or "").strip()
            l_id = str(l_info.get("id"))
            first_division_leagues.append({
                "id": l_id,
                "name": l_name,
                "country": country_name,
                "players_pool": f"First Division • All {l_name} Squads",
            })

    if not first_division_leagues:
        return sorted(FALLBACK_FIRST_DIVISION_LEAGUES, key=_league_sort_key)

    first_division_leagues.sort(key=_league_sort_key)
    set_cached(cache_key, first_division_leagues)
    return first_division_leagues


# Handles normalize player pos fields.
def _normalize_player_pos_fields(player: dict) -> dict:
    enriched = dict(player)
    pos_full, pos_code = normalize_position(enriched.get("position") or enriched.get("pos_code"))
    if not enriched.get("position"):
        enriched["position"] = pos_full
    enriched["pos_code"] = enriched.get("pos_code") if enriched.get("pos_code") in {"ATT", "MID", "DEF", "GK"} else pos_code
    return enriched


# Handles ensure league bounds initialized.
def _ensure_league_bounds_initialized(chosen_league_ids: list[str] | None) -> None:
    if not chosen_league_ids:
        return
    league_set_key = make_league_pool_key(chosen_league_ids)
    bounds_key = f"contract_pool_bounds_v{CONTRACT_VALUATION_VERSION}:{get_current_season()}:{league_set_key}"
    # This runs when get cached(bounds key) is missing.
    if get_cached(bounds_key) is None:
        league_objs = [{"id": str(lid)} for lid in chosen_league_ids if str(lid).strip()]
        if league_objs:
            get_draft_pool_for_chosen_leagues(league_objs)


# Handles player request.
def playerRequest(playerName: str, chosen_league_ids: list[str] | None = None) -> list[dict]:
    cleanName = playerName.strip()
    # This runs when the number of clean name is less than 3.
    if len(cleanName) < 3:
        raise ValueError("API-Football requires at least 3 characters to search.")

    _ensure_league_bounds_initialized(chosen_league_ids)

    parts = cleanName.split()
    api_search_term = parts[-1]
    season = get_current_season()
    cache_key = f"player_profiles_v2:{season}:{api_search_term.lower()}"

    # Check the permanent cache first
    results = get_cached(cache_key)
    # This runs when results is missing.
    if results is None:
        try:
            response = requests.get(
                f"{BASE_URL}/players/profiles",
                headers=HEADERS,
                params={"search": api_search_term},
                timeout=10,
            )
            response.raise_for_status()

            results = []
            for entry in response.json().get("response", []):
                p = entry.get("player", {})
                results.append({
                    "id": p.get("id"),
                    "name": p.get("name"),
                    "firstname": p.get("firstname"),
                    "lastname": p.get("lastname"),
                    "nationality": p.get("nationality"),
                    "age": p.get("age"),
                    "position": p.get("position"),
                    "photo": p.get("photo"),
                })
            set_cached(cache_key, results)
        except requests.RequestException:
            # Fallback to curated player pools if API-Football is unreachable
            def _fold(s: str) -> str:
                return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii").lower()

            needle = _fold(cleanName)
            fallback_matches = []
            seen_ids = set()
            for pool_list in CURATED_LEAGUE_PLAYERS.values():
                for cp in pool_list:
                    # This runs when cp['id'] is included in already processed identifiers.
                    if cp["id"] in seen_ids:
                        continue
                    # This runs when needle is included in _fold(cp.get('name', '')) or _fold(api search term) is included in _fold(cp.get('name', '')).
                    if needle in _fold(cp.get("name", "")) or _fold(api_search_term) in _fold(cp.get("name", "")):
                        seen_ids.add(cp["id"])
                        name_tokens = (cp.get("name") or "").split()
                        fallback_matches.append({
                            "id": cp["id"],
                            "name": cp.get("name"),
                            "firstname": name_tokens[0] if name_tokens else "",
                            "lastname": " ".join(name_tokens[1:]) if len(name_tokens) > 1 else "",
                            "nationality": cp.get("nationality"),
                            "age": cp.get("age"),
                            "position": cp.get("position"),
                            "pos_code": cp.get("pos_code"),
                            "role": cp.get("role"),
                            "proj_pts": cp.get("proj_pts"),
                            "photo": f"https://media.api-sports.io/football/players/{cp['id']}.png",
                        })
            # This runs when fallback matches.
            if fallback_matches:
                results = fallback_matches
            else:
                raise

    normalized_candidates = [_normalize_player_pos_fields(p) for p in results if isinstance(p, dict)]

    # This runs when the number of parts is greater than 1.
    if len(parts) > 1:
        first_name = parts[0].lower()
        narrowed = [
            p for p in normalized_candidates
            if first_name in (p.get("firstname") or "").lower()
            or first_name in (p.get("name") or "").lower()
        ]
        # This runs when narrowed.
        if narrowed:
            normalized_candidates = narrowed

    # Perform up to 3 on-demand `/players?id=...` stat lookups when search is reasonably focused
    max_lookups = 3 if len(normalized_candidates) <= 6 else 1
    return resolve_players_batch_contracts(
        normalized_candidates,
        league_ids=chosen_league_ids,
        max_network_lookups=max_lookups,
    )


# Handles player request by id.
def playerRequestByID(id: str, chosen_league_ids: list[str] | None = None):
    clean_id = str(id).strip()
    if not clean_id or not clean_id.isdigit():
        raise ValueError("A valid numeric player ID is required.")

    _ensure_league_bounds_initialized(chosen_league_ids)

    target_id = int(clean_id)
    season = get_current_season()
    cache_key = f"player_profile_v2:{season}:{target_id}"

    # Check direct ID cache entry first
    cached_player = get_cached(cache_key)
    # This runs when cached player is available.
    if cached_player is not None:
        if not cached_player:
            return {}
        norm = _normalize_player_pos_fields(cached_player)
        return resolve_players_batch_contracts([norm], league_ids=chosen_league_ids, max_network_lookups=1)[0]

    # Check this season's profile-search cache to avoid unnecessary API calls
    cache = cache_load()
    for key, value in cache.items():
        if key.startswith(f"player_profiles_v2:{season}:") and isinstance(value, list):
            for player in value:
                if isinstance(player, dict) and str(player.get("id")) == str(target_id):
                    norm = _normalize_player_pos_fields(player)
                    enriched = resolve_players_batch_contracts([norm], league_ids=chosen_league_ids, max_network_lookups=1)[0]
                    set_cached(cache_key, enriched)
                    return enriched

    # Query API-Football /players/profiles by player ID
    response = requests.get(
        f"{BASE_URL}/players/profiles",
        headers=HEADERS,
        params={"player": target_id},
        timeout=10,
    )
    response.raise_for_status()

    entries = response.json().get("response", [])
    if not entries:
        return {}

    p = entries[0].get("player", {})
    norm = _normalize_player_pos_fields({
        "id": p.get("id"),
        "name": p.get("name"),
        "firstname": p.get("firstname"),
        "lastname": p.get("lastname"),
        "nationality": p.get("nationality"),
        "age": p.get("age"),
        "position": p.get("position"),
        "photo": p.get("photo"),
    })
    player_info = resolve_players_batch_contracts([norm], league_ids=chosen_league_ids, max_network_lookups=1)[0]
    set_cached(cache_key, player_info)
    return player_info


# Handles refresh player profiles by id.
def refresh_player_profiles_by_id(player_ids: list[int | str]) -> tuple[dict[int, dict], list[int]]:
    """Re-fetch current player profiles by API ID (falling back to cached profiles) and refresh season search caches."""
    season = get_current_season()
    refreshed: dict[int, dict] = {}
    failed_ids: list[int] = []
    attempted_ids: set[int] = set()
    cache = cache_load()

    for raw_id in player_ids:
        try:
            player_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        # This runs when player id is at most 0 or player id is at least 1000000 or player id is included in attempted ids.
        if player_id <= 0 or player_id >= 1_000_000 or player_id in attempted_ids:
            continue
        attempted_ids.add(player_id)

        cached_entry = cache.get(f"player_profile_v2:{season}:{player_id}")
        # This runs when cached entry has the expected dict format and cached entry.get('id').
        if isinstance(cached_entry, dict) and cached_entry.get("id"):
            refreshed[player_id] = _normalize_player_pos_fields(cached_entry)
            continue

        try:
            response = requests.get(
                f"{BASE_URL}/players/profiles",
                headers=HEADERS,
                params={"player": player_id},
                timeout=4,
            )
            response.raise_for_status()
            entries = response.json().get("response", [])
        except requests.RequestException:
            failed_ids.append(player_id)
            continue

        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            failed_ids.append(player_id)
            continue

        player = entries[0].get("player") or {}
        profile = _normalize_player_pos_fields({
            "id": player.get("id"),
            "name": player.get("name"),
            "firstname": player.get("firstname"),
            "lastname": player.get("lastname"),
            "nationality": player.get("nationality"),
            "age": player.get("age"),
            "position": player.get("position"),
            "photo": player.get("photo"),
        })
        if not profile.get("id"):
            failed_ids.append(player_id)
            continue

        refreshed[player_id] = profile
        cache[f"player_profile_v2:{season}:{player_id}"] = profile
        for key, value in cache.items():
            if key.startswith(f"player_profiles_v2:{season}:") and isinstance(value, list):
                for index, cached_player in enumerate(value):
                    # This runs when cached player has the expected dict format and str(cached player.get('id')) equals str(player id).
                    if isinstance(cached_player, dict) and str(cached_player.get("id")) == str(player_id):
                        value[index] = {**cached_player, **profile}
        cache_save(cache)
        fetch_player_statistics_by_id_cached(player_id, force_refresh=False)

    return refreshed, failed_ids


# Handles normalize position.
def normalize_position(raw_pos: str | None) -> tuple[str, str]:
    cleaned = (raw_pos or "").strip().lower()
    for key, val in POSITION_CODE_MAP.items():
        if key in cleaned:
            return val
    return ("Midfielder", "MID")


# Handles ensure balanced league pool.
def ensure_balanced_league_pool(league_obj: dict, existing_players: list[dict], min_scale: int = 1) -> list[dict]:
    """Ensure a chosen league always has sufficient ATT, MID, DEF, and GK players for all bots and players."""
    lid = str(league_obj.get("id") or "39")
    lname = (league_obj.get("name") or f"League {lid}").strip()
    lcountry = (league_obj.get("country") or "International").strip()
    league_label = f"{lname} ({lcountry})"

    pool = []
    seen_ids = set()
    seen_names = set()

    for p in existing_players:
        if not isinstance(p, dict):
            continue
        pname = (p.get("name") or "").strip()
        if not pname or pname.lower() in seen_names:
            continue
        pid = p.get("id")
        is_synthetic = bool(p.get("is_synthetic"))
        # This runs when pid is available and pid is included in already processed identifiers.
        if pid is not None and pid in seen_ids:
            continue
        # This runs when pid is missing.
        if pid is None:
            pid = int(lid) * 100000 + len(pool) + 1
            is_synthetic = True
        pos_full, pos_code = normalize_position(p.get("position") or p.get("pos_code"))
        # This runs when a the player record.get('a position code') is included in {'att', 'mid', 'def', 'gk'}.
        if p.get("pos_code") in {"ATT", "MID", "DEF", "GK"}:
            pos_code = p["pos_code"]
            pos_full = {"ATT": "Attacker", "MID": "Midfielder", "DEF": "Defender", "GK": "Goalkeeper"}[pos_code]

        seen_ids.add(pid)
        seen_names.add(pname.lower())
        entry_dict = {
            "id": pid,
            "name": pname,
            "role": p.get("role") or f"{pos_full} • {lname}",
            "position": pos_full,
            "pos_code": pos_code,
            "age": int(p.get("age") or 25),
            "nationality": p.get("nationality") or lcountry,
            "photo": p.get("photo") or (None if is_synthetic else f"https://media.api-sports.io/football/players/{pid}.png"),
            "league_id": lid,
            "league_name": lname,
            "league_country": lcountry,
            "league_label": league_label,
            "proj_pts": round(float(p.get("proj_pts") or 190.0), 1),
            "contract_value": int(p.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE),
            "contract_label": p.get("contract_label") or format_contract_value(MIN_PLAYER_CONTRACT_VALUE),
        }
        # This runs when is synthetic.
        if is_synthetic:
            entry_dict["is_synthetic"] = True
        # This runs when a the player record.get('statistics') has the expected list format.
        if isinstance(p.get("statistics"), list):
            entry_dict["statistics"] = p["statistics"]
        pool.append(entry_dict)

    # Minimum counts per position in this league so even a 1-league draft with up to 16 teams never runs out
    required_by_pos = {
        "ATT": max(8, 3 * min_scale),
        "MID": max(8, 3 * min_scale),
        "DEF": max(10, 4 * min_scale),
        "GK": max(4, 1 * min_scale),
    }
    pos_templates = {
        "ATT": ("Attacker", ["Striker", "Right Winger", "Left Winger", "Centre-Forward"], 186.0),
        "MID": ("Midfielder", ["Attacking Mid", "Central Midfield", "Deep Playmaker", "Box-to-Box Mid"], 182.0),
        "DEF": ("Defender", ["Centre-Back", "Right-Back", "Left-Back", "Wing-Back"], 172.0),
        "GK": ("Goalkeeper", ["Goalkeeper", "Shot Stopper"], 166.0),
    }
    archetype_surnames = [
        "Silva", "Martínez", "Costa", "Fernández", "Alvarez", "Santos", "Méndez", "Rojas",
        "Kovač", "Lindqvist", "Bauer", "Moreau", "Diallo", "Rossi", "Pereira", "Vargas",
    ]
    archetype_firsts = [
        "Lucas", "Mateo", "Gabriel", "Leo", "Marco", "Hugo", "Adrián", "Tomás",
        "Enzo", "Nico", "Julián", "Rafael", "Daniel", "Alex", "David", "Bruno",
    ]

    seed_num = int(lid) if lid.isdigit() else 99
    for pos_code, min_needed in required_by_pos.items():
        current_pos_count = sum(1 for item in pool if item["pos_code"] == pos_code)
        pos_full, role_list, base_pts = pos_templates[pos_code]
        idx = 0
        while current_pos_count < min_needed:
            idx += 1
            first = archetype_firsts[(seed_num + idx * 3 + len(pool)) % len(archetype_firsts)]
            last = archetype_surnames[(seed_num + idx * 5 + len(pool)) % len(archetype_surnames)]
            gen_name = f"{first} {last} ({lname[:3].upper()} #{idx})" if f"{first} {last}".lower() in seen_names else f"{first} {last}"
            gen_id = seed_num * 100000 + 9000 + len(pool) + idx
            while gen_id in seen_ids:
                gen_id += 1
            role_title = role_list[idx % len(role_list)]
            pts = round(base_pts - (idx * 2.1) + ((seed_num + idx) % 5) * 0.4, 1)
            age = 20 + ((seed_num + idx * 2) % 12)

            seen_ids.add(gen_id)
            seen_names.add(gen_name.lower())
            pool.append({
                "id": gen_id,
                "name": gen_name,
                "role": f"{role_title} • {lname}",
                "position": pos_full,
                "pos_code": pos_code,
                "age": age,
                "nationality": lcountry,
                "photo": None,
                "league_id": lid,
                "league_name": lname,
                "league_country": lcountry,
                "league_label": league_label,
                "proj_pts": max(140.0, pts),
                "is_synthetic": True,
                "contract_value": MIN_PLAYER_CONTRACT_VALUE,
                "contract_label": format_contract_value(MIN_PLAYER_CONTRACT_VALUE),
            })
            current_pos_count += 1

    return pool


# Handles extract api player seed.
def _extract_api_player_seed(entry: dict, league_obj: dict) -> dict | None:
    p = entry.get("player") or {}
    pid = p.get("id")
    pname = (p.get("name") or "").strip()
    if not pid or not pname:
        return None
    stats_list = entry.get("statistics") if isinstance(entry.get("statistics"), list) else []
    stat = select_primary_statistics_entry(stats_list) or {}
    games = stat.get("games") if isinstance(stat.get("games"), dict) else {}
    team_info = stat.get("team") if isinstance(stat.get("team"), dict) else {}
    goals_info = stat.get("goals") if isinstance(stat.get("goals"), dict) else {}
    pos_full, pos_code = normalize_position(games.get("position"))
    raw_rating = games.get("rating")
    try:
        rating_val = float(raw_rating) if raw_rating else 6.8
    except (TypeError, ValueError):
        rating_val = 6.8
    goals_total = int(goals_info.get("total") or 0)
    assists_total = int(goals_info.get("assists") or 0)
    minutes_val = int(games.get("minutes") or 0)
    min_bonus = min(minutes_val / 2000.0, 1.0) * 18.0
    proj_pts = round(148.0 + rating_val * 7.5 + min_bonus + goals_total * 2.2 + assists_total * 1.6, 1)
    club_name = (team_info.get("name") or league_obj.get("name") or "").strip()
    return {
        "id": pid,
        "name": pname,
        "role": f"{pos_full} • {club_name}" if club_name else pos_full,
        "position": pos_full,
        "pos_code": pos_code,
        "age": p.get("age") or 25,
        "nationality": p.get("nationality") or league_obj.get("country") or "International",
        "photo": p.get("photo"),
        "proj_pts": proj_pts,
        "statistics": stats_list,
    }


# Handles get league players pool.
def get_league_players_pool(league_obj: dict, min_scale: int = 1) -> list[dict]:
    """Fetch and cache draftable players (with `/players` & `/players/topscorers` statistics) for a single chosen league."""
    lid = str(league_obj.get("id") or "39").strip()
    season = get_current_season()
    cache_key = f"league_draft_pool_v3:{season}:{lid}"
    cached = get_cached(cache_key)
    if isinstance(cached, list) and cached:
        return ensure_balanced_league_pool(league_obj, cached, min_scale=min_scale)

    api_by_id: dict[int, dict] = {}
    stats_to_cache: dict[str, dict] = {}
    hit_rate_limit = False
    season_unavailable = False

    season_entries: list[dict] = []

    for endpoint in ("/players/topscorers", "/players"):
        try:
            resp = requests.get(
                f"{BASE_URL}{endpoint}",
                headers=HEADERS,
                params={"league": lid, "season": season},
                timeout=6,
            )
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException:
            hit_rate_limit = True
            break

        errors = payload.get("errors")
        # This runs when errors.
        if errors:
            err_str = str(errors).lower()
            # This runs when 'ratelimit' is included in err str or 'too many requests' is included in err str or 'limit' is included in err str.
            if "ratelimit" in err_str or "too many requests" in err_str or "limit" in err_str:
                hit_rate_limit = True
            if "plan" in err_str or "season" in err_str:
                season_unavailable = True
            break

        resp_list = payload.get("response") or []
        # This runs when resp list has the expected list format.
        if isinstance(resp_list, list):
            season_entries.extend(resp_list)

    for entry in season_entries:
        if not isinstance(entry, dict):
            continue
        parsed = _extract_api_player_seed(entry, league_obj)
        if parsed and parsed["id"] not in api_by_id:
            api_by_id[int(parsed["id"])] = parsed
            # This runs when parsed.get('statistics').
            if parsed.get("statistics"):
                stats_to_cache[player_stats_cache_key(parsed["id"], season)] = {
                    "season": season,
                    "statistics": parsed["statistics"],
                }

    curated = CURATED_LEAGUE_PLAYERS.get(lid, [])
    merged_seed: list[dict] = []
    consumed_api_ids: set[int] = set()

    # Attach real API-Football `statistics[]` onto curated stars whenever returned by API
    for cp in curated:
        cp_copy = dict(cp)
        cp_id = int(cp_copy.get("id") or -1)
        api_match = api_by_id.get(cp_id)
        # This runs when api match.
        if api_match:
            consumed_api_ids.add(cp_id)
            # This runs when api match.get('statistics').
            if api_match.get("statistics"):
                cp_copy["statistics"] = api_match["statistics"]
            if api_match.get("photo") and not cp_copy.get("photo"):
                cp_copy["photo"] = api_match["photo"]
        merged_seed.append(cp_copy)

    for api_pid, api_p in api_by_id.items():
        if api_pid not in consumed_api_ids:
            merged_seed.append(api_p)

    balanced = ensure_balanced_league_pool(league_obj, merged_seed, min_scale=min_scale)

    # Persist per-player statistics and the league seed pool (skip permanent pool cache if rate-limited mid-fetch)
    if stats_to_cache or (not hit_rate_limit and not season_unavailable):
        cache = cache_load()
        cache.update(stats_to_cache)
        if not hit_rate_limit and not season_unavailable:
            # Store compact seed entries in cache; statistics use season-scoped keys.
            compact_pool = [{k: v for k, v in item.items() if k != "statistics"} for item in balanced]
            cache[cache_key] = compact_pool
        cache_save(cache)

    return balanced


# Handles get draft pool for chosen leagues.
def get_draft_pool_for_chosen_leagues(chosen_leagues: list[dict], total_teams: int = 8) -> list[dict]:
    """Build the unified draft pool from the active league's chosen leagues and value contracts per specification."""
    norm_leagues = normalize_chosen_leagues(chosen_leagues)
    if not norm_leagues:
        norm_leagues = normalize_chosen_leagues(FALLBACK_FIRST_DIVISION_LEAGUES[:1])

    # Scale per-league minimums so total players across chosen leagues easily cover all teams' 11 slots
    per_league_scale = max(2, (total_teams + len(norm_leagues) - 1) // len(norm_leagues) + 1)

    combined: list[dict] = []
    seen_ids = set()
    for lg in norm_leagues:
        lg_players = get_league_players_pool(lg, min_scale=per_league_scale)
        for p in lg_players:
            pid = p["id"]
            # This runs when pid is included in already processed identifiers.
            if pid in seen_ids:
                pid = int(str(lg["id"])) * 1000000 + pid
                p = dict(p, id=pid)
            seen_ids.add(pid)
            combined.append(p)

    # Stage 1 & Stage 2 across the full player pool P, with `{player_id: V_i}` caching
    chosen_ids = [str(lg["id"]) for lg in norm_leagues]
    valued_pool = evaluate_and_cache_pool_contracts(combined, league_ids=chosen_ids)

    valued_pool.sort(
        key=lambda item: (
            -int(item.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE),
            -float(item.get("proj_pts") or 0.0),
            item.get("name") or "",
        )
    )
    for rank_idx, player in enumerate(valued_pool, start=1):
        player["rank"] = rank_idx
    return valued_pool


# Weekly Squad Player Fixtures (Mon–Sun) with API-Football + Cached Fallback

WEEKDAY_SPECS: list[tuple[int, str, str]] = [
    (0, "MON", "Monday"),
    (1, "TUE", "Tuesday"),
    (2, "WED", "Wednesday"),
    (3, "THU", "Thursday"),
    (4, "FRI", "Friday"),
    (5, "SAT", "Saturday"),
    (6, "SUN", "Sunday"),
]

_PHOTO_PLAYER_ID_RE = re.compile(r"/players/(\d+)\.png")

_NON_CLUB_ROLE_TOKENS = {
    "recruited call-up",
    "players tab",
    "post-draft call-up",
    "call-up",
    "international",
}

_CLUB_CANONICAL_ALIASES: dict[str, str] = {
    "psg": "paris saint germain",
    "paris saint germain": "paris saint germain",
    "paris st germain": "paris saint germain",
    "fc bayern munchen": "bayern munich",
    "bayern munchen": "bayern munich",
    "bayern munich": "bayern munich",
    "bayer 04 leverkusen": "bayer leverkusen",
    "bayer leverkusen": "bayer leverkusen",
    "borussia monchengladbach": "borussia monchengladbach",
    "borussia mgladbach": "borussia monchengladbach",
    "rb leipzig": "rb leipzig",
    "vfb stuttgart": "vfb stuttgart",
    "inter": "inter milan",
    "internazionale": "inter milan",
    "fc internazionale": "inter milan",
    "inter milan": "inter milan",
    "milan": "ac milan",
    "ac milan": "ac milan",
    "atletico madrid": "atletico madrid",
    "club atletico de madrid": "atletico madrid",
    "athletic club": "athletic club",
    "athletic bilbao": "athletic club",
    "fc barcelona": "barcelona",
    "barcelona": "barcelona",
    "barcelona sc": "barcelona sc",
    "tottenham": "tottenham",
    "tottenham hotspur": "tottenham",
    "newcastle": "newcastle",
    "newcastle united": "newcastle",
    "manchester city": "manchester city",
    "man city": "manchester city",
    "manchester united": "manchester united",
    "man united": "manchester united",
    "wolverhampton": "wolves",
    "wolverhampton wanderers": "wolves",
    "wolves": "wolves",
    "brighton": "brighton",
    "brighton and hove albion": "brighton",
    "west ham": "west ham",
    "west ham united": "west ham",
    "nottingham forest": "nottingham forest",
    "psv": "psv eindhoven",
    "psv eindhoven": "psv eindhoven",
    "sporting cp": "sporting cp",
    "sporting lisbon": "sporting cp",
    "fc porto": "fc porto",
    "porto": "fc porto",
    "sl benfica": "benfica",
    "benfica": "benfica",
    "as monaco": "monaco",
    "monaco": "monaco",
    "olympique marseille": "marseille",
    "marseille": "marseille",
    "olympique lyonnais": "lyon",
    "lyon": "lyon",
    "losc lille": "lille",
    "lille": "lille",
    "ogc nice": "nice",
    "nice": "nice",
    "atletico mineiro": "atletico mineiro",
    "atletico mg": "atletico mineiro",
    "sao paulo": "sao paulo",
    "tigres uanl": "tigres uanl",
    "tigres": "tigres uanl",
    "club america": "club america",
    "america": "club america",
    "cf monterrey": "monterrey",
    "monterrey": "monterrey",
    "inter miami": "inter miami",
    "inter miami cf": "inter miami",
    "los angeles fc": "lafc",
    "lafc": "lafc",
    "la galaxy": "la galaxy",
    "los angeles galaxy": "la galaxy",
    "independiente del valle": "independiente del valle",
    "ldu quito": "ldu quito",
    "liga de quito": "ldu quito",
}

_CLUB_SHORT_CODES: dict[str, str] = {
    "arsenal": "ARS",
    "aston villa": "AVL",
    "bournemouth": "BOU",
    "brentford": "BRE",
    "brighton": "BHA",
    "chelsea": "CHE",
    "crystal palace": "CRY",
    "everton": "EVE",
    "fulham": "FUL",
    "liverpool": "LIV",
    "manchester city": "MCI",
    "manchester united": "MUN",
    "newcastle": "NEW",
    "nottingham forest": "NFO",
    "tottenham": "TOT",
    "west ham": "WHU",
    "wolves": "WOL",
    "real madrid": "RMA",
    "barcelona": "BAR",
    "atletico madrid": "ATM",
    "athletic club": "ATH",
    "villarreal": "VIL",
    "real sociedad": "RSO",
    "real betis": "BET",
    "sevilla": "SEV",
    "valencia": "VAL",
    "girona": "GIR",
    "las palmas": "LPA",
    "celta vigo": "CEL",
    "bayern munich": "BAY",
    "bayer leverkusen": "B04",
    "borussia dortmund": "BVB",
    "rb leipzig": "RBL",
    "vfb stuttgart": "VFB",
    "borussia monchengladbach": "BMG",
    "eintracht frankfurt": "SGE",
    "sc freiburg": "SCF",
    "vfl wolfsburg": "WOB",
    "inter milan": "INT",
    "ac milan": "MIL",
    "juventus": "JUV",
    "napoli": "NAP",
    "as roma": "ROM",
    "roma": "ROM",
    "lazio": "LAZ",
    "ss lazio": "LAZ",
    "atalanta": "ATA",
    "fiorentina": "FIO",
    "bologna": "BOL",
    "paris saint germain": "PSG",
    "lille": "LIL",
    "marseille": "OM",
    "lyon": "OL",
    "monaco": "MON",
    "nice": "NIC",
    "lens": "LEN",
    "rc lens": "LEN",
    "rennes": "REN",
    "palmeiras": "PAL",
    "flamengo": "FLA",
    "botafogo": "BOT",
    "atletico mineiro": "CAM",
    "fluminense": "FLU",
    "corinthians": "COR",
    "sao paulo": "SAO",
    "gremio": "GRE",
    "internacional": "SCI",
    "independiente del valle": "IDV",
    "ldu quito": "LDU",
    "barcelona sc": "BSC",
    "emelec": "EME",
    "universidad catolica": "UCA",
    "aucas": "AUC",
    "inter miami": "MIA",
    "lafc": "LAF",
    "la galaxy": "LAG",
    "columbus crew": "CLB",
    "fc cincinnati": "CIN",
    "seattle sounders": "SEA",
    "new york city fc": "NYC",
    "psv eindhoven": "PSV",
    "feyenoord": "FEY",
    "ajax": "AJA",
    "az alkmaar": "AZ",
    "fc twente": "TWE",
    "sporting cp": "SCP",
    "benfica": "BEN",
    "fc porto": "POR",
    "sc braga": "BRA",
    "tigres uanl": "TIG",
    "club america": "AME",
    "monterrey": "MTY",
    "toluca": "TOL",
    "cruz azul": "CAZ",
    "guadalajara": "GUA",
    "pumas unam": "PUM",
}

_LEAGUE_FALLBACK_CLUBS: dict[str, list[str]] = {
    "39": ["Manchester City", "Arsenal", "Liverpool", "Chelsea", "Tottenham", "Manchester United", "Newcastle", "Aston Villa", "Brighton", "Fulham"],
    "140": ["Real Madrid", "Barcelona", "Atlético Madrid", "Athletic Club", "Villarreal", "Real Sociedad", "Real Betis", "Sevilla", "Girona", "Las Palmas"],
    "78": ["Bayern Munich", "Bayer Leverkusen", "Borussia Dortmund", "RB Leipzig", "VfB Stuttgart", "Eintracht Frankfurt", "Borussia Mönchengladbach", "SC Freiburg"],
    "135": ["Inter Milan", "AC Milan", "Juventus", "Napoli", "Atalanta", "AS Roma", "Lazio", "Fiorentina"],
    "61": ["Paris Saint Germain", "AS Monaco", "Lille", "Marseille", "Lyon", "Nice", "RC Lens", "Rennes"],
    "71": ["Palmeiras", "Flamengo", "Botafogo", "Atlético Mineiro", "Fluminense", "Corinthians", "São Paulo", "Grêmio"],
    "242": ["Independiente del Valle", "LDU Quito", "Barcelona SC", "Universidad Catolica", "Emelec", "Aucas"],
    "253": ["Inter Miami", "LAFC", "LA Galaxy", "Columbus Crew", "FC Cincinnati", "Seattle Sounders"],
    "88": ["PSV Eindhoven", "Feyenoord", "Ajax", "AZ Alkmaar", "FC Twente", "FC Utrecht"],
    "94": ["Sporting CP", "Benfica", "FC Porto", "SC Braga", "Vitória SC", "Famalicão"],
    "262": ["Club América", "Tigres UANL", "Monterrey", "Toluca", "Cruz Azul", "Guadalajara"],
}


# Handles fold ascii.
def _fold_ascii(text: str | None) -> str:
    folded = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", folded)
    return " ".join(cleaned.split())


# Handles canonical club key.
def _canonical_club_key(club_name: str | None) -> str:
    norm = _fold_ascii(club_name)
    if not norm:
        return ""
    return _CLUB_CANONICAL_ALIASES.get(norm, norm)


# Handles get club short code.
def get_club_short_code(club_name: str | None) -> str:
    canon = _canonical_club_key(club_name)
    # This runs when canon is included in _CLUB_SHORT_CODES.
    if canon in _CLUB_SHORT_CODES:
        return _CLUB_SHORT_CODES[canon]
    raw_norm = _fold_ascii(club_name)
    # This runs when raw norm is included in _CLUB_SHORT_CODES.
    if raw_norm in _CLUB_SHORT_CODES:
        return _CLUB_SHORT_CODES[raw_norm]

    skip_affixes = {"fc", "cf", "sc", "ac", "as", "cd", "ud", "rc", "rcd", "sv", "vfb", "vfl", "tsg", "club", "deportivo", "fk", "sk", "bk"}
    tokens = [tok for tok in raw_norm.split() if tok and not tok.isdigit() and tok not in skip_affixes]
    if not tokens:
        tokens = [tok for tok in raw_norm.split() if tok]
    if not tokens:
        return "OPP"
    # This runs when the number of tokens equals 1.
    if len(tokens) == 1:
        return tokens[0][:3].upper()
    # This runs when the number of tokens is at least 3.
    if len(tokens) >= 3:
        return "".join(t[0] for t in tokens[:3]).upper()
    # Two words (e.g. "Crystal Palace" -> "CRY" or initials + second word letters)
    first, second = tokens[0], tokens[1]
    # This runs when the number of first is at most 2.
    if len(first) <= 2:
        return (first + second)[:3].upper()
    return (first[:2] + second[0]).upper()


# Handles deterministic int.
def _deterministic_int(seed_text: str) -> int:
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


# Handles build curated player index.
def _build_curated_player_index() -> tuple[dict[int, tuple[str, str]], dict[str, tuple[str, str]], dict[str, str]]:
    by_id: dict[int, tuple[str, str]] = {}
    by_name: dict[str, tuple[str, str]] = {}
    club_to_lid: dict[str, str] = {}
    for lid, plist in CURATED_LEAGUE_PLAYERS.items():
        for cp in plist:
            role = cp.get("role") or ""
            club = role.split("•", 1)[1].strip() if "•" in role else ""
            if not club:
                continue
            pid = cp.get("id")
            # This runs when pid has the expected int format.
            if isinstance(pid, int):
                by_id[pid] = (club, str(lid))
            pname = _fold_ascii(cp.get("name"))
            # This runs when pname.
            if pname:
                by_name[pname] = (club, str(lid))
            club_to_lid[_canonical_club_key(club)] = str(lid)
    for lid, clubs in _LEAGUE_FALLBACK_CLUBS.items():
        for cl in clubs:
            club_to_lid.setdefault(_canonical_club_key(cl), str(lid))
    return by_id, by_name, club_to_lid


# Handles resolve player club and league.
def resolve_player_club_and_league(
    player: dict,
    league_name_by_id: dict[str, str],
    default_league_id: str = "39",
) -> tuple[str | None, str, str]:
    """Return (club_name_or_none, league_id, league_name) for a squad player."""
    by_id, by_name, club_to_lid = _build_curated_player_index()

    known_league_names = {
        _fold_ascii(lg.get("name")) for lg in FALLBACK_FIRST_DIVISION_LEAGUES if lg.get("name")
    } | {
        _fold_ascii(lname) for lname in league_name_by_id.values() if lname
    } | {"liga pro", "post draft call up", "players tab"}

    raw_pid = player.get("id")
    orig_pid = None
    if isinstance(raw_pid, int):
        orig_pid = raw_pid
    elif isinstance(raw_pid, str) and raw_pid.isdigit():
        orig_pid = int(raw_pid)

    photo_url = str(player.get("photo") or "")
    m_photo = _PHOTO_PLAYER_ID_RE.search(photo_url)
    photo_pid = int(m_photo.group(1)) if m_photo else None

    curated_hit = (
        (by_id.get(orig_pid) if orig_pid is not None else None)
        or (by_id.get(photo_pid) if photo_pid is not None else None)
        or by_name.get(_fold_ascii(player.get("name")))
    )

    role = str(player.get("role") or "")
    role_club = None
    # This runs when '•' is included in role.
    if "•" in role:
        candidate = role.split("•", 1)[1].strip()
        cand_fold = _fold_ascii(candidate)
        p_lname_fold = _fold_ascii(player.get("league_name"))
        if (
            candidate
            and cand_fold not in _NON_CLUB_ROLE_TOKENS
            and cand_fold != p_lname_fold
            and cand_fold not in known_league_names
        ):
            role_club = candidate

    club_name = role_club or (curated_hit[0] if curated_hit else None)
    lid = str(player.get("league_id") or "").strip()
    if not lid and curated_hit:
        lid = curated_hit[1]
    if not lid and club_name:
        lid = club_to_lid.get(_canonical_club_key(club_name), "")
    if not lid:
        lid = default_league_id

    lname = (
        league_name_by_id.get(lid)
        or (player.get("league_name") if _fold_ascii(player.get("league_name")) not in _NON_CLUB_ROLE_TOKENS | {"post draft call up"} else None)
        or next((lg["name"] for lg in FALLBACK_FIRST_DIVISION_LEAGUES if str(lg["id"]) == lid), f"League {lid}")
    )
    return club_name, lid, lname


# Handles fetch league weekly fixtures cached.
def _fetch_league_weekly_fixtures_cached(
    league_id: str,
    week_start: date,
    week_end: date,
    skip_network: bool = False,
) -> tuple[str, list[dict], bool]:
    """
    Fetch API-Football fixtures for a league across [week_start, week_end], cached in api_cache.json.
    Returns (status, fixtures_list, api_plan_or_quota_blocked).
    """
    week_key = f"weekly_fixtures_v1:{league_id}:{week_start.isoformat()}"
    cached = get_cached(week_key)
    if isinstance(cached, dict) and "status" in cached:
        return str(cached.get("status")), list(cached.get("fixtures") or []), cached.get("status") == "blocked"

    # This runs when skip network.
    if skip_network:
        return "skipped", [], True

    season_candidates = [week_start.year]
    for season in season_candidates:
        try:
            resp = requests.get(
                f"{BASE_URL}/fixtures",
                headers=HEADERS,
                params={
                    "league": league_id,
                    "season": season,
                    "from": week_start.isoformat(),
                    "to": week_end.isoformat(),
                },
                timeout=5,
            )
            resp.raise_for_status()
            payload = resp.json()
        except requests.RequestException:
            return "network_error", [], True

        errors = payload.get("errors")
        # This runs when errors.
        if errors:
            # Plan / season / daily-limit restriction from API-Football
            err_str = str(errors).lower()
            if "plan" in err_str or "season" in err_str or "limit" in err_str or "requests" in err_str:
                if season == season_candidates[-1] or "limit" in err_str or "requests" in err_str or "plan" in err_str:
                    set_cached(week_key, {"status": "blocked", "fixtures": []})
                    return "blocked", [], True
            continue

        raw_entries = payload.get("response") or []
        parsed: list[dict] = []
        for entry in raw_entries:
            fx = entry.get("fixture") or {}
            lg = entry.get("league") or {}
            tms = entry.get("teams") or {}
            goals = entry.get("goals") or {}
            home_name = ((tms.get("home") or {}).get("name") or "").strip()
            away_name = ((tms.get("away") or {}).get("name") or "").strip()
            raw_iso = (fx.get("date") or "").strip()
            if not home_name or not away_name or not raw_iso:
                continue
            try:
                dt = datetime.fromisoformat(raw_iso.replace("Z", "+00:00"))
                # This runs when dt.tzinfo is available.
                if dt.tzinfo is not None:
                    dt = dt.astimezone()
                local_date = dt.date()
                kickoff = dt.strftime("%H:%M")
            except ValueError:
                local_date_str = raw_iso[:10]
                try:
                    local_date = date.fromisoformat(local_date_str)
                except ValueError:
                    continue
                kickoff = raw_iso[11:16] if len(raw_iso) >= 16 else "15:00"

            if not (week_start <= local_date <= week_end):
                continue

            status_short = ((fx.get("status") or {}).get("short") or "NS").upper()
            parsed.append({
                "fixture_id": fx.get("id"),
                "date_iso": local_date.isoformat(),
                "day_index": (local_date - week_start).days,
                "kickoff": kickoff,
                "home": home_name,
                "away": away_name,
                "home_key": _canonical_club_key(home_name),
                "away_key": _canonical_club_key(away_name),
                "competition": (lg.get("name") or "").strip(),
                "status_short": status_short,
                "home_goals": goals.get("home"),
                "away_goals": goals.get("away"),
            })

        # This runs when parsed.
        if parsed:
            set_cached(week_key, {"status": "ok", "fixtures": parsed})
            return "ok", parsed, False

    set_cached(week_key, {"status": "empty", "fixtures": []})
    return "empty", [], False


BOT_SMART_LOCK_THRESHOLD = 7


# Handles match kickoff datetime.
def _match_kickoff_datetime(match_date: date, kickoff: str | None) -> datetime:
    raw = (kickoff or "15:00").strip()
    try:
        parts = raw.split(":")
        hour = max(0, min(23, int(parts[0])))
        minute = max(0, min(59, int(parts[1]))) if len(parts) > 1 else 0
    except (ValueError, IndexError):
        hour, minute = 15, 0
    return datetime(match_date.year, match_date.month, match_date.day, hour, minute)


# Handles format match item.
def _format_match_item(
    player_club: str,
    opponent_club: str,
    is_home: bool,
    day_index: int,
    week_start: date,
    kickoff: str,
    competition: str,
    status_short: str = "NS",
    home_goals=None,
    away_goals=None,
    match_key: str = "",
    fixture_id=None,
    source: str = "fallback",
    now: datetime | None = None,
) -> dict:
    cur_now = now or datetime.now()
    opp_code = get_club_short_code(opponent_club)
    tag = f"vs {opp_code}" if is_home else f"@ {opp_code}"
    match_date = week_start + timedelta(days=day_index)
    kickoff_dt = _match_kickoff_datetime(match_date, kickoff)
    day_short_title = WEEKDAY_SPECS[day_index][2][:3]
    date_str = f"{day_short_title}, {match_date.strftime('%b')} {match_date.day}"
    home_team = player_club if is_home else opponent_club
    away_team = opponent_club if is_home else player_club

    finished_codes = {"FT", "AET", "PEN"}
    live_codes = {"1H", "HT", "2H", "ET", "P", "LIVE"}
    postponed_codes = {"PST", "CANC", "ABD", "TBD"}

    # This runs when source equals 'api'.
    if source == "api":
        is_passed = (status_short in finished_codes) or (
            status_short not in postponed_codes
            and cur_now >= kickoff_dt + timedelta(hours=2, minutes=15)
        )
    else:
        is_passed = (status_short in finished_codes) or (
            cur_now >= kickoff_dt + timedelta(hours=2)
        )

    # This runs when is passed and (home goals is missing or empty.
    if is_passed and (home_goals is None or away_goals is None):
        seed_id = match_key or f"{week_start.isoformat()}:{day_index}:{home_team}:{away_team}"
        home_goals, away_goals = generate_deterministic_match_score(seed_id)
        status_short = "FT"

    # This runs when is passed and home goals is available and (away goals is available).
    if is_passed and home_goals is not None and away_goals is not None:
        time_or_state = status_short if status_short in finished_codes else "FT"
        matchup = f"{home_team} {home_goals}–{away_goals} {away_team}"
    # This runs when status short is included in live codes and home goals is available and (away goals is available).
    elif status_short in live_codes and home_goals is not None and away_goals is not None:
        time_or_state = f"LIVE ({status_short})"
        matchup = f"{home_team} {home_goals}–{away_goals} {away_team}"
    else:
        time_or_state = kickoff or "TBD"
        matchup = f"{home_team} vs {away_team}"

    comp_suffix = f" ({competition})" if competition else ""
    base_tooltip = f"{date_str} • {time_or_state} — {matchup}{comp_suffix}"
    resolved_key = match_key or f"{source}:{week_start.isoformat()}:{day_index}:{_canonical_club_key(home_team)}:{_canonical_club_key(away_team)}"

    return {
        "match_key": resolved_key,
        "fixture_id": fixture_id,
        "source": source,
        "day_index": day_index,
        "date_iso": match_date.isoformat(),
        "tag": tag,
        "is_home": is_home,
        "opp_code": opp_code,
        "opponent": opponent_club,
        "club": player_club,
        "kickoff": kickoff,
        "competition": competition,
        "status_short": status_short,
        "home_goals": home_goals,
        "away_goals": away_goals,
        "is_passed": is_passed,
        "base_tooltip": base_tooltip,
        "tooltip": base_tooltip,
    }


# Handles build fallback league schedule.
def _build_fallback_league_schedule(
    league_id: str,
    league_name: str,
    extra_clubs: list[str],
    week_start: date,
    now: datetime | None = None,
) -> tuple[dict[str, list[dict]], list[str]]:
    """
    Build a deterministic club-level fallback schedule for a league & week so teammates
    share identical matches and opposing clubs mirror home/away fixtures accurately.
    Every club plays 1 early/midweek match (Mon–Thu) and 1 weekend match (Fri–Sun).
    """
    cur_now = now or datetime.now()
    base_clubs = list(_LEAGUE_FALLBACK_CLUBS.get(league_id, []))
    seen_keys = {_canonical_club_key(c) for c in base_clubs if c}

    for cp in CURATED_LEAGUE_PLAYERS.get(league_id, []):
        role = cp.get("role") or ""
        # This runs when '•' is included in role.
        if "•" in role:
            c_name = role.split("•", 1)[1].strip()
            ck = _canonical_club_key(c_name)
            if c_name and ck and ck not in seen_keys:
                base_clubs.append(c_name)
                seen_keys.add(ck)

    for c_name in extra_clubs:
        ck = _canonical_club_key(c_name)
        if c_name and ck and ck not in seen_keys:
            base_clubs.append(c_name)
            seen_keys.add(ck)

    generic_extras = [
        f"{league_name} United",
        f"Real {league_name}",
        f"Sporting {league_name}",
        f"Athletic {league_name}",
        f"Dynamo {league_name}",
        f"Racing {league_name}",
    ]
    for g_club in generic_extras:
        # This runs when the number of base clubs is at least 8 and the number of base clubs % 2 equals 0.
        if len(base_clubs) >= 8 and len(base_clubs) % 2 == 0:
            break
        ck = _canonical_club_key(g_club)
        if ck not in seen_keys:
            base_clubs.append(g_club)
            seen_keys.add(ck)

    # This runs when the number of base clubs % 2 equals 1.
    if len(base_clubs) % 2 == 1:
        filler = f"{league_name} FC"
        base_clubs.append(filler)

    week_iso = week_start.isoformat()
    ordered_clubs = sorted(
        base_clubs,
        key=lambda c: _deterministic_int(f"weekend:{league_id}:{week_iso}:{_canonical_club_key(c)}"),
    )

    weekend_slots = [
        (4, "20:00"),  # Friday night
        (5, "12:30"),  # Saturday early
        (5, "15:00"),  # Saturday afternoon
        (5, "17:30"),  # Saturday evening
        (5, "20:00"),  # Saturday late
        (6, "14:00"),  # Sunday early
        (6, "16:30"),  # Sunday afternoon
        (6, "19:45"),  # Sunday night
    ]

    by_club_key: dict[str, list[tuple[int, dict]]] = {}
    weekend_pair_keys: set[frozenset[str]] = set()

    for pair_idx in range(0, len(ordered_clubs) - 1, 2):
        home_club = ordered_clubs[pair_idx]
        away_club = ordered_clubs[pair_idx + 1]
        slot_seed = _deterministic_int(f"wkslot:{league_id}:{week_iso}:{pair_idx}")
        day_idx, kickoff = weekend_slots[slot_seed % len(weekend_slots)]
        fx_key = f"fb:{league_id}:{week_iso}:wk:{pair_idx // 2}"

        match_dt = _match_kickoff_datetime(week_start + timedelta(days=day_idx), kickoff)
        # This runs when cur now is at least match dt + timedelta(hours=2).
        if cur_now >= match_dt + timedelta(hours=2):
            st_short = "FT"
            hg, ag = generate_deterministic_match_score(fx_key)
        # This runs when cur now is at least match dt.
        elif cur_now >= match_dt:
            st_short = "LIVE"
            hg, ag = generate_deterministic_match_score(fx_key)
        else:
            st_short = "NS"
            hg, ag = None, None

        hk = _canonical_club_key(home_club)
        ak = _canonical_club_key(away_club)
        weekend_pair_keys.add(frozenset((hk, ak)))

        by_club_key.setdefault(hk, []).append((
            day_idx,
            _format_match_item(
                home_club, away_club, True, day_idx, week_start, kickoff, league_name,
                status_short=st_short, home_goals=hg, away_goals=ag, match_key=fx_key,
                source="fallback", now=cur_now,
            ),
        ))
        by_club_key.setdefault(ak, []).append((
            day_idx,
            _format_match_item(
                away_club, home_club, False, day_idx, week_start, kickoff, league_name,
                status_short=st_short, home_goals=hg, away_goals=ag, match_key=fx_key,
                source="fallback", now=cur_now,
            ),
        ))

    # Early/midweek fixture (Mon / Tue / Wed / Thu) for all clubs
    midweek_order = sorted(
        base_clubs,
        key=lambda c: _deterministic_int(f"midweek:{league_id}:{week_iso}:{_canonical_club_key(c)}"),
    )
    # This runs when the number of midweek order is at least 4.
    if len(midweek_order) >= 4:
        has_dup = any(
            frozenset((_canonical_club_key(midweek_order[i]), _canonical_club_key(midweek_order[i + 1]))) in weekend_pair_keys
            for i in range(0, len(midweek_order) - 1, 2)
        )
        # This runs when has dup.
        if has_dup:
            midweek_order = midweek_order[1:] + midweek_order[:1]

    midweek_slots = [
        (0, "19:45"),  # Monday evening
        (0, "21:00"),  # Monday night
        (1, "18:45"),  # Tuesday early
        (1, "20:45"),  # Tuesday evening
        (1, "21:00"),  # Tuesday night
        (2, "20:00"),  # Wednesday night
        (3, "20:00"),  # Thursday night
    ]
    midweek_pairs_count = len(midweek_order) // 2
    for m_idx in range(midweek_pairs_count):
        c1 = midweek_order[m_idx * 2]
        c2 = midweek_order[m_idx * 2 + 1]
        ms_seed = _deterministic_int(f"mwslot:{league_id}:{week_iso}:{m_idx}")
        m_day, m_kickoff = midweek_slots[ms_seed % len(midweek_slots)]
        cup_label = f"{league_name} Cup" if m_day in (1, 2, 3) else league_name
        fx_key = f"fb:{league_id}:{week_iso}:mw:{m_idx}"

        match_dt = _match_kickoff_datetime(week_start + timedelta(days=m_day), m_kickoff)
        # This runs when cur now is at least match dt + timedelta(hours=2).
        if cur_now >= match_dt + timedelta(hours=2):
            st_short = "FT"
            hg, ag = generate_deterministic_match_score(fx_key)
        # This runs when cur now is at least match dt.
        elif cur_now >= match_dt:
            st_short = "LIVE"
            hg, ag = generate_deterministic_match_score(fx_key)
        else:
            st_short = "NS"
            hg, ag = None, None

        k1 = _canonical_club_key(c1)
        k2 = _canonical_club_key(c2)
        by_club_key.setdefault(k1, []).append((
            m_day,
            _format_match_item(
                c1, c2, True, m_day, week_start, m_kickoff, cup_label,
                status_short=st_short, home_goals=hg, away_goals=ag, match_key=fx_key,
                source="fallback", now=cur_now,
            ),
        ))
        by_club_key.setdefault(k2, []).append((
            m_day,
            _format_match_item(
                c2, c1, False, m_day, week_start, m_kickoff, cup_label,
                status_short=st_short, home_goals=hg, away_goals=ag, match_key=fx_key,
                source="fallback", now=cur_now,
            ),
        ))

    finalized: dict[str, list[dict]] = {}
    for ck, pairs in by_club_key.items():
        pairs.sort(key=lambda item: (item[0], item[1]["kickoff"]))
        finalized[ck] = [{"day_index": d_idx, "match": m_obj} for d_idx, m_obj in pairs]

    return finalized, base_clubs


# Handles build league weekly context.
def _build_league_weekly_context(
    active_league: dict | None,
    extra_players: list[dict] | None = None,
    now: datetime | None = None,
) -> dict:
    cur_now = now or datetime.now()
    today = cur_now.date()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)

    league_name_by_id: dict[str, str] = {}
    default_lid = "39"
    if isinstance(active_league, dict):
        chosen = active_league.get("leagues") or []
        for idx, lg in enumerate(chosen):
            # This runs when a the league record has the expected dict format and a the league record.get('id').
            if isinstance(lg, dict) and lg.get("id"):
                lid_str = str(lg["id"]).strip()
                league_name_by_id[lid_str] = (lg.get("name") or f"League {lid_str}").strip()
                # This runs when idx equals 0.
                if idx == 0:
                    default_lid = lid_str

    all_players: list[dict] = []
    seen_obj_ids: set[int] = set()

    if isinstance(active_league, dict) and isinstance(active_league.get("draft_state"), dict):
        ds = active_league["draft_state"]
        for bucket_name in ("rosters", "bench_rosters", "taxi_rosters"):
            bucket = ds.get(bucket_name)
            if not isinstance(bucket, dict):
                continue
            for slot_list in bucket.values():
                if not isinstance(slot_list, list):
                    continue
                for s_item in slot_list:
                    pl = s_item.get("player") if isinstance(s_item, dict) else None
                    if isinstance(pl, dict) and id(pl) not in seen_obj_ids:
                        seen_obj_ids.add(id(pl))
                        all_players.append(pl)

    for pl in (extra_players or []):
        if isinstance(pl, dict) and id(pl) not in seen_obj_ids:
            seen_obj_ids.add(id(pl))
            all_players.append(pl)

    clubs_by_lid: dict[str, list[str]] = {}
    needed_lids: list[str] = []
    resolved_by_obj: dict[int, tuple[str | None, str, str]] = {}

    for pl in all_players:
        club_name, lid, lname = resolve_player_club_and_league(
            pl, league_name_by_id, default_league_id=default_lid
        )
        league_name_by_id.setdefault(lid, lname)
        resolved_by_obj[id(pl)] = (club_name, lid, lname)
        # This runs when club name.
        if club_name:
            clubs_by_lid.setdefault(lid, []).append(club_name)
        if lid not in needed_lids:
            needed_lids.append(lid)

    if not needed_lids:
        needed_lids.append(default_lid)

    api_fixtures_by_lid: dict[str, list[dict]] = {}
    api_blocked = False
    for lid in needed_lids:
        status, fx_list, blocked = _fetch_league_weekly_fixtures_cached(
            lid, week_start, week_end, skip_network=api_blocked
        )
        # This runs when blocked.
        if blocked:
            api_blocked = True
        # This runs when status equals 'ok' and fx list.
        if status == "ok" and fx_list:
            api_fixtures_by_lid[lid] = fx_list

    fallback_by_lid: dict[str, tuple[dict[str, list[dict]], list[str]]] = {}
    for lid in needed_lids:
        fallback_by_lid[lid] = _build_fallback_league_schedule(
            lid,
            league_name_by_id.get(lid, f"League {lid}"),
            clubs_by_lid.get(lid, []),
            week_start,
            now=cur_now,
        )

    api_fixture_stats_mem: dict[int, dict] = {}

    # Handles score match for player.
    def score_match_for_player(pl: dict, pos_code: str, m_item: dict) -> dict:
        # This runs when m item.get('home goals') is available and m item.get('away goals') is available.
        if m_item.get("home_goals") is not None and m_item.get("away_goals") is not None:
            hg = int(m_item["home_goals"])
            ag = int(m_item["away_goals"])
        else:
            hg, ag = generate_deterministic_match_score(m_item["match_key"])
        team_scored = hg if m_item["is_home"] else ag
        team_conceded = ag if m_item["is_home"] else hg

        fx_id = m_item.get("fixture_id")
        if fx_id and not api_blocked:
            nonlocal_blocked = False
            fx_int = int(fx_id)
            if fx_int not in api_fixture_stats_mem:
                api_fixture_stats_mem[fx_int] = fetch_fixture_player_stats_cached(fx_int, skip_network=False)
            fx_stats = api_fixture_stats_mem[fx_int]
            # This runs when fx stats.get('status') equals 'blocked'.
            if fx_stats.get("status") == "blocked":
                nonlocal_blocked = True
            if not nonlocal_blocked and fx_stats.get("status") == "ok":
                by_pid = fx_stats.get("by_player_id") or {}
                by_nm = fx_stats.get("by_name") or {}
                cand_ids = []
                for k_id in ("original_player_id", "id"):
                    # This runs when pl.get(k id) is available.
                    if pl.get(k_id) is not None:
                        cand_ids.append(str(pl[k_id]))
                m_ph = _PHOTO_PLAYER_ID_RE.search(str(pl.get("photo") or ""))
                # This runs when m ph.
                if m_ph:
                    cand_ids.append(m_ph.group(1))
                stat_hit = next((by_pid[cid] for cid in cand_ids if cid in by_pid), None)
                # This runs when stat hit is missing.
                if stat_hit is None:
                    p_nm = (pl.get("name") or "").strip().lower()
                    stat_hit = by_nm.get(p_nm)
                # This runs when stat hit has the expected dict format.
                if isinstance(stat_hit, dict):
                    return calculate_match_fantasy_points(
                        stat_hit,
                        pos_code=pos_code,
                        team_conceded=team_conceded,
                    )

        return score_deterministic_player_match(
            pl,
            pos_code=pos_code,
            fixture_seed=m_item["match_key"],
            team_scored=team_scored,
            team_conceded=team_conceded,
        )

    # Handles build player schedule.
    def build_player_schedule(pl: dict, slot_pos_code: str | None = None) -> list[dict]:
        meta = resolved_by_obj.get(id(pl))
        # This runs when meta is missing.
        if meta is None:
            meta = resolve_player_club_and_league(pl, league_name_by_id, default_league_id=default_lid)
            if meta[1] not in fallback_by_lid:
                fallback_by_lid[meta[1]] = _build_fallback_league_schedule(
                    meta[1], meta[2], [meta[0]] if meta[0] else [], week_start, now=cur_now
                )
        club_name, lid, lname = meta
        eff_pos = normalize_pos_code(pl.get("pos_code") or slot_pos_code, pl.get("position"))

        matches_by_day: dict[int, list[dict]] = {d_idx: [] for d_idx, _, _ in WEEKDAY_SPECS}
        api_fx = api_fixtures_by_lid.get(lid)

        # This runs when api fx and club name.
        if api_fx and club_name:
            target_key = _canonical_club_key(club_name)
            for fx in api_fx:
                fx_key = f"api:{fx.get('fixture_id') or (fx['date_iso'] + ':' + fx['home_key'] + ':' + fx['away_key'])}"
                # This runs when fx['home key'] equals target key.
                if fx["home_key"] == target_key:
                    matches_by_day[fx["day_index"]].append(
                        _format_match_item(
                            fx["home"], fx["away"], True, fx["day_index"], week_start,
                            fx["kickoff"], fx["competition"] or lname,
                            status_short=fx["status_short"], home_goals=fx["home_goals"],
                            away_goals=fx["away_goals"], match_key=fx_key,
                            fixture_id=fx.get("fixture_id"), source="api", now=cur_now,
                        )
                    )
                # This runs when fx['away key'] equals target key.
                elif fx["away_key"] == target_key:
                    matches_by_day[fx["day_index"]].append(
                        _format_match_item(
                            fx["away"], fx["home"], False, fx["day_index"], week_start,
                            fx["kickoff"], fx["competition"] or lname,
                            status_short=fx["status_short"], home_goals=fx["home_goals"],
                            away_goals=fx["away_goals"], match_key=fx_key,
                            fixture_id=fx.get("fixture_id"), source="api", now=cur_now,
                        )
                    )
        else:
            fb_map, fb_clubs = fallback_by_lid[lid]
            resolved_club = club_name
            if not resolved_club and fb_clubs:
                pick_idx = _deterministic_int(f"assign:{lid}:{pl.get('id')}:{pl.get('name')}") % len(fb_clubs)
                resolved_club = fb_clubs[pick_idx]
            target_key = _canonical_club_key(resolved_club)
            for entry in fb_map.get(target_key, []):
                matches_by_day[entry["day_index"]].append(dict(entry["match"]))

        week_schedule: list[dict] = []
        for d_idx, d_short, d_full in WEEKDAY_SPECS:
            d_date = week_start + timedelta(days=d_idx)
            day_matches: list[dict] = []
            for m_raw in matches_by_day[d_idx]:
                m_copy = dict(m_raw)
                # This runs when m copy.get('is passed').
                if m_copy.get("is_passed"):
                    score_res = score_match_for_player(pl, eff_pos, m_copy)
                    m_copy["points"] = int(score_res["points"])
                    m_copy["played"] = bool(score_res["played"])
                    m_copy["minutes"] = int(score_res["minutes"])
                    m_copy["stat_summary"] = score_res["summary"]
                    m_copy["breakdown"] = score_res["breakdown"]
                else:
                    m_copy["points"] = None
                    m_copy["played"] = False
                    m_copy["minutes"] = 0
                    m_copy["stat_summary"] = ""
                    m_copy["breakdown"] = {}
                m_copy["is_locked"] = False
                m_copy["can_lock"] = False
                m_copy["is_locked_out"] = False
                day_matches.append(m_copy)

            week_schedule.append({
                "day_index": d_idx,
                "day_short": d_short,
                "day_name": d_full,
                "date_iso": d_date.isoformat(),
                "date_label": f"{d_date.strftime('%b')} {d_date.day}",
                "is_today": d_date == today,
                "matches": day_matches,
            })
        return week_schedule

    return {
        "now": cur_now,
        "today": today,
        "week_start": week_start,
        "week_end": week_end,
        "week_iso": week_start.isoformat(),
        "build_player_schedule": build_player_schedule,
    }


# Handles annotate user player locks.
def _annotate_user_player_locks(
    player: dict,
    week_schedule: list[dict],
    is_starting_xi: bool,
    locked_entry: dict | None,
) -> None:
    player["is_starting_xi"] = is_starting_xi
    player["locked_match"] = locked_entry
    player["is_week_locked"] = locked_entry is not None

    for day in week_schedule:
        for m in day["matches"]:
            is_locked_match = bool(
                is_starting_xi
                and locked_entry is not None
                and str(locked_entry.get("match_key")) == str(m.get("match_key"))
            )
            # This runs when is locked match and locked entry is available.
            if is_locked_match and locked_entry is not None:
                m["points"] = int(locked_entry.get("points", m.get("points") or 0))
            can_lock = bool(is_starting_xi and m.get("is_passed") and locked_entry is None)
            is_locked_out = bool(is_starting_xi and locked_entry is not None and not is_locked_match)

            m["is_locked"] = is_locked_match
            m["can_lock"] = can_lock
            m["is_locked_out"] = is_locked_out

            tip = m.get("base_tooltip") or m.get("tooltip") or ""
            # This runs when m.get('is passed') and m.get('points') is available.
            if m.get("is_passed") and m.get("points") is not None:
                pts_val = int(m["points"])
                pts_word = "pt" if abs(pts_val) == 1 else "pts"
                stat_txt = f" ({m['stat_summary']})" if m.get("stat_summary") else ""
                tip = f"{tip} • {pts_val} {pts_word}{stat_txt}"
                # This runs when is locked match.
                if is_locked_match:
                    tip = f"{tip} • LOCKED IN"
                # This runs when can lock.
                elif can_lock:
                    tip = f"{tip} • Click to lock in points"
                # This runs when is locked out and locked entry.
                elif is_locked_out and locked_entry:
                    tip = f"{tip} • Locked out ({locked_entry.get('day_short')} locked)"
                elif not is_starting_xi:
                    tip = f"{tip} • Bench/Taxi (Starting XI locks only)"
            # This runs when is locked out and locked entry.
            elif is_locked_out and locked_entry:
                tip = f"{tip} • Locked out ({locked_entry.get('day_short')} locked)"
            m["tooltip"] = tip

    player["week_schedule"] = week_schedule


# Handles sync bot weekly locks.
def _sync_bot_weekly_locks(active_league: dict, ctx: dict) -> bool:
    """
    Evaluate passed matches chronologically for every AI bot team's Starting XI players.
    Smart lock-in rule: lock a passed game immediately if it is the player's last game
    of the week OR if it scored `>= BOT_SMART_LOCK_THRESHOLD` (7+ pts); once locked,
    no other game can be selected for that player for the rest of the week.
    """
    draft_state = active_league.get("draft_state")
    if not isinstance(draft_state, dict):
        return False
    rosters = draft_state.get("rosters")
    if not isinstance(rosters, dict):
        return False

    week_iso = ctx["week_iso"]
    weekly_locks = draft_state.setdefault("weekly_locks", {})
    week_locks = weekly_locks.setdefault(week_iso, {})
    build_sched = ctx["build_player_schedule"]
    cur_now = ctx["now"]
    changed = False

    for tm in (active_league.get("teams") or []):
        if not isinstance(tm, dict) or tm.get("is_user"):
            continue
        tid = str(tm.get("id") or "")
        if not tid:
            continue
        team_locks = week_locks.setdefault(tid, {})
        bot_slots = rosters.get(tid) or []
        for slot_entry in bot_slots:
            if not isinstance(slot_entry, dict):
                continue
            pl = slot_entry.get("player")
            # This runs when not isinstance(pl, dict) or pl.get('id') is missing.
            if not isinstance(pl, dict) or pl.get("id") is None:
                continue
            pid_str = str(pl["id"])
            if pid_str in team_locks:
                continue

            sched = build_sched(pl, slot_entry.get("pos_code"))
            chronological_matches: list[tuple[str, dict]] = []
            for day in sched:
                for m in day["matches"]:
                    chronological_matches.append((day["day_short"], m))

            for idx, (day_short, m) in enumerate(chronological_matches):
                if not m.get("is_passed"):
                    continue
                has_later_match = idx < (len(chronological_matches) - 1)
                pts = int(m.get("points") or 0)
                if (not has_later_match) or (pts >= BOT_SMART_LOCK_THRESHOLD):
                    team_locks[pid_str] = {
                        "player_id": pl["id"],
                        "player_name": pl.get("name") or "Player",
                        "pos_code": normalize_pos_code(pl.get("pos_code") or slot_entry.get("pos_code"), pl.get("position")),
                        "match_key": m["match_key"],
                        "day_short": day_short,
                        "tag": m["tag"],
                        "points": pts,
                        "summary": m.get("stat_summary") or "",
                        "locked_at": cur_now.isoformat(timespec="seconds"),
                    }
                    changed = True
                    break

    # This runs when changed.
    if changed:
        league_code = str(active_league.get("code") or "").strip()
        # This runs when league code.
        if league_code:
            from services.draft_service import save_league_draft_state
            save_league_draft_state(league_code, draft_state)

    return changed


# Handles compute weekly standings snapshot.
def _compute_weekly_standings_snapshot(active_league: dict | None, week_start: date, week_end: date) -> dict:
    week_iso = week_start.isoformat()
    week_label = f"{week_start.strftime('%b')} {week_start.day} – {week_end.strftime('%b')} {week_end.day}"

    if not isinstance(active_league, dict):
        return {
            "week_start": week_iso,
            "week_end": week_end.isoformat(),
            "week_label": week_label,
            "user_weekly_points": 0,
            "user_locked_count": 0,
            "user_signed_xi_count": 0,
            "total_xi_slots": 11,
            "user_rank": 1,
            "total_teams": 0,
            "weekly_standings": [],
            "by_team_id": {},
        }

    draft_state = active_league.get("draft_state") if isinstance(active_league.get("draft_state"), dict) else {}
    rosters = draft_state.get("rosters") if isinstance(draft_state.get("rosters"), dict) else {}
    weekly_locks = draft_state.get("weekly_locks") if isinstance(draft_state.get("weekly_locks"), dict) else {}
    week_locks = weekly_locks.get(week_iso) if isinstance(weekly_locks.get(week_iso), dict) else {}

    teams = active_league.get("teams") or []
    standings: list[dict] = []

    for tm in teams:
        if not isinstance(tm, dict):
            continue
        tid = str(tm.get("id") or "")
        is_user = bool(tm.get("is_user") or tid == "user")
        slot_list = rosters.get(tid) if isinstance(rosters.get(tid), list) else []
        xi_pids = {
            str(s["player"]["id"])
            for s in slot_list
            if isinstance(s, dict) and isinstance(s.get("player"), dict) and s["player"].get("id") is not None
        }
        t_locks_map = week_locks.get(tid) if isinstance(week_locks.get(tid), dict) else {}
        valid_locks = [
            lk for pid_k, lk in t_locks_map.items()
            if isinstance(lk, dict) and (not xi_pids or pid_k in xi_pids)
        ]
        weekly_points = sum(int(lk.get("points") or 0) for lk in valid_locks)
        standings.append({
            "team_id": tid,
            "team_name": str(tm.get("name") or tid),
            "manager": str(tm.get("manager") or ("@" + str(active_league.get("creator_username") or "you") if is_user else "AI Bot")),
            "is_user": is_user,
            "weekly_points": weekly_points,
            "locked_count": len(valid_locks),
            "signed_xi_count": len(xi_pids),
            "total_xi_slots": 11,
            "locked_picks": sorted(
                valid_locks,
                key=lambda item: (-int(item.get("points") or 0), str(item.get("player_name") or "")),
            ),
        })

    standings.sort(
        key=lambda row: (
            -row["weekly_points"],
            -row["locked_count"],
            0 if row["is_user"] else 1,
            row["team_name"].lower(),
        )
    )
    for rank_idx, row in enumerate(standings, start=1):
        row["rank"] = rank_idx

    by_team_id = {row["team_id"]: row for row in standings}
    user_row = next((r for r in standings if r["is_user"]), None)

    return {
        "week_start": week_iso,
        "week_end": week_end.isoformat(),
        "week_label": week_label,
        "user_weekly_points": user_row["weekly_points"] if user_row else 0,
        "user_locked_count": user_row["locked_count"] if user_row else 0,
        "user_signed_xi_count": user_row["signed_xi_count"] if user_row else 0,
        "total_xi_slots": 11,
        "user_rank": user_row["rank"] if user_row else 1,
        "total_teams": len(standings),
        "weekly_standings": standings,
        "by_team_id": by_team_id,
    }


# Handles evaluate league weekly state.
def evaluate_league_weekly_state(
    active_league: dict | None,
    team_summary: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """
    Sync AI bot smart lock-ins for the current Mon–Sun week, optionally enrich `team_summary`
    player tiles with weekly schedules, passed-game fantasy points, and lock states, and return
    the league-wide weekly scoreboard snapshot (`weekly_state`).
    """
    extra_players: list[dict] = []
    if isinstance(team_summary, dict):
        for grp_key in ("drafted_players", "bench_players", "taxi_players"):
            for slot_item in (team_summary.get(grp_key) or []):
                if isinstance(slot_item, dict) and isinstance(slot_item.get("player"), dict):
                    extra_players.append(slot_item["player"])

    ctx = _build_league_weekly_context(active_league, extra_players=extra_players, now=now)

    if isinstance(active_league, dict):
        _sync_bot_weekly_locks(active_league, ctx)

    if isinstance(team_summary, dict):
        ds = active_league.get("draft_state") if (isinstance(active_league, dict) and isinstance(active_league.get("draft_state"), dict)) else {}
        w_locks = ((ds.get("weekly_locks") or {}).get(ctx["week_iso"]) or {}) if isinstance(ds, dict) else {}
        user_locks = w_locks.get("user") if isinstance(w_locks.get("user"), dict) else {}
        build_sched = ctx["build_player_schedule"]

        for grp_key, is_xi in (("drafted_players", True), ("bench_players", False), ("taxi_players", False)):
            for slot_item in (team_summary.get(grp_key) or []):
                if not isinstance(slot_item, dict) or not isinstance(slot_item.get("player"), dict):
                    continue
                pl = slot_item["player"]
                sched = build_sched(pl, slot_item.get("pos_code"))
                locked_entry = user_locks.get(str(pl.get("id"))) if (is_xi and pl.get("id") is not None) else None
                _annotate_user_player_locks(pl, sched, is_starting_xi=is_xi, locked_entry=locked_entry)

    weekly_state = _compute_weekly_standings_snapshot(
        active_league, ctx["week_start"], ctx["week_end"]
    )
    if isinstance(team_summary, dict):
        team_summary["weekly_state"] = weekly_state
    return weekly_state


# Handles enrich team summary with weekly matches.
def enrich_team_summary_with_weekly_matches(
    team_summary: dict,
    active_league: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """
    Attach a 7-day Monday–Sunday `week_schedule` list (including passed-game fantasy points
    and lock state) to every signed player on `team_summary`, and attach `weekly_state`.
    """
    if not isinstance(team_summary, dict):
        return team_summary
    evaluate_league_weekly_state(active_league, team_summary=team_summary, now=now)
    return team_summary


# Handles lock user player match.
def lock_user_player_match(
    league_code: str,
    user,
    player_id: int,
    match_key: str,
    now: datetime | None = None,
) -> tuple[dict | None, str | None]:
    """
    Lock a played match for a Starting XI player on the user's squad for the current week.
    Once locked, no other game can be selected for that player this week, and its fantasy
    points are added to the user team's weekly total.
    """
    from services.draft_service import save_league_draft_state
    from services.league_service import get_user_leagues

    user_leagues = get_user_leagues(user)
    target_league = next(
        (lg for lg in user_leagues if str(lg.get("code")) == str(league_code)),
        None,
    )
    if not target_league:
        return None, "League not found."

    draft_state = target_league.get("draft_state")
    if not isinstance(draft_state, dict):
        return None, "Your squad has no drafted Starting XI players yet."

    rosters = draft_state.get("rosters") if isinstance(draft_state.get("rosters"), dict) else {}
    user_xi_slots = rosters.get("user") if isinstance(rosters.get("user"), list) else []

    pid_str = str(player_id)
    xi_slot = next(
        (
            s for s in user_xi_slots
            if isinstance(s, dict)
            and isinstance(s.get("player"), dict)
            and str(s["player"].get("id")) == pid_str
        ),
        None,
    )
    # This runs when xi slot is missing.
    if xi_slot is None:
        for reserve_key in ("bench_rosters", "taxi_rosters"):
            r_map = draft_state.get(reserve_key) if isinstance(draft_state.get(reserve_key), dict) else {}
            for s in (r_map.get("user") or []):
                if isinstance(s, dict) and isinstance(s.get("player"), dict) and str(s["player"].get("id")) == pid_str:
                    return None, "Only Starting XI players can lock weekly match scores."
        return None, "Player was not found in your Starting XI."

    ctx = _build_league_weekly_context(target_league, now=now)
    _sync_bot_weekly_locks(target_league, ctx)

    week_iso = ctx["week_iso"]
    weekly_locks = draft_state.setdefault("weekly_locks", {})
    week_locks = weekly_locks.setdefault(week_iso, {})
    user_locks = week_locks.setdefault("user", {})

    if pid_str in user_locks:
        existing = user_locks[pid_str]
        return (
            None,
            f"{existing.get('player_name', 'This player')} is already locked for this week ({existing.get('day_short')} {existing.get('tag')} • {existing.get('points')} pts).",
        )

    pl = xi_slot["player"]
    sched = ctx["build_player_schedule"](pl, xi_slot.get("pos_code"))

    matched_day = None
    matched_game = None
    for day in sched:
        for m in day["matches"]:
            if str(m.get("match_key")) == str(match_key):
                matched_day = day
                matched_game = m
                break
        # This runs when the matching fixture is available.
        if matched_game is not None:
            break

    # This runs when the matching fixture is missing or empty.
    if matched_game is None or matched_day is None:
        return None, "Selected match was not found on this player's schedule for the current week."

    if not matched_game.get("is_passed"):
        return None, "You can only lock a match after it has been played."

    locked_record = {
        "player_id": pl["id"],
        "player_name": pl.get("name") or "Player",
        "pos_code": normalize_pos_code(pl.get("pos_code") or xi_slot.get("pos_code"), pl.get("position")),
        "match_key": matched_game["match_key"],
        "day_short": matched_day["day_short"],
        "tag": matched_game["tag"],
        "points": int(matched_game.get("points") or 0),
        "summary": matched_game.get("stat_summary") or "",
        "locked_at": ctx["now"].isoformat(timespec="seconds"),
    }
    user_locks[pid_str] = locked_record
    save_league_draft_state(str(target_league["code"]), draft_state)

    weekly_state = _compute_weekly_standings_snapshot(
        target_league, ctx["week_start"], ctx["week_end"]
    )
    return {
        "locked": locked_record,
        "weekly_state": weekly_state,
    }, None
