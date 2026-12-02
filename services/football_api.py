import unicodedata
import requests

from config import BASE_URL, HEADERS
from constants import (
    CURATED_LEAGUE_PLAYERS,
    FALLBACK_FIRST_DIVISION_LEAGUES,
    FIRST_DIVISION_LEAGUE_IDS_BY_COUNTRY,
    MULTI_COUNTRY_NAMES,
    PLACEHOLDER_PLAYER_CONTRACT_LABEL,
    PLACEHOLDER_PLAYER_CONTRACT_VALUE,
    POSITION_CODE_MAP,
)
from services.cache_service import cache_load, get_cached, set_cached
from services.league_service import normalize_chosen_leagues


def _league_sort_key(league: dict) -> tuple[str, str]:
    def _norm(val: str) -> str:
        return unicodedata.normalize("NFKD", val or "").encode("ascii", "ignore").decode("ascii").lower()
    return (_norm(league.get("name", "")), _norm(league.get("country", "")))


def get_first_division_leagues() -> list[dict]:
    cache_key = "leagues:first_division_single_country_v1"
    cached_leagues = get_cached(cache_key)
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
        # Exclude multi-country / international competitions (e.g. World, Champions League)
        if not country_name or not country_code or country_name.lower() in MULTI_COUNTRY_NAMES:
            continue

        by_country.setdefault(country_name, []).append(entry)

    first_division_leagues = []
    for country_name, entries in by_country.items():
        chosen_entry = None
        target_id = FIRST_DIVISION_LEAGUE_IDS_BY_COUNTRY.get(country_name)
        if target_id is not None:
            chosen_entry = next(
                (e for e in entries if (e.get("league") or {}).get("id") == target_id),
                None,
            )
        if chosen_entry is None and len(entries) == 1:
            chosen_entry = entries[0]
        if chosen_entry is None and entries:
            chosen_entry = min(entries, key=lambda e: (e.get("league") or {}).get("id", 999999))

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


def _attach_placeholder_contract(player: dict) -> dict:
    enriched = dict(player)
    pos_full, pos_code = normalize_position(enriched.get("position") or enriched.get("pos_code"))
    if not enriched.get("position"):
        enriched["position"] = pos_full
    enriched["pos_code"] = enriched.get("pos_code") if enriched.get("pos_code") in {"ATT", "MID", "DEF", "GK"} else pos_code
    enriched["contract_value"] = PLACEHOLDER_PLAYER_CONTRACT_VALUE
    enriched["contract_label"] = PLACEHOLDER_PLAYER_CONTRACT_LABEL
    return enriched


def playerRequest(playerName: str) -> list[dict]:
    cleanName = playerName.strip()
    if len(cleanName) < 3:
        raise ValueError("API-Football requires at least 3 characters to search.")

    parts = cleanName.split()
    api_search_term = parts[-1]
    cache_key = f"player_profiles:{api_search_term.lower()}"

    # Check the permanent cache first
    results = get_cached(cache_key)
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
                    "contract_value": PLACEHOLDER_PLAYER_CONTRACT_VALUE,
                    "contract_label": PLACEHOLDER_PLAYER_CONTRACT_LABEL,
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
                    if cp["id"] in seen_ids:
                        continue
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
                            "contract_value": PLACEHOLDER_PLAYER_CONTRACT_VALUE,
                            "contract_label": PLACEHOLDER_PLAYER_CONTRACT_LABEL,
                        })
            if fallback_matches:
                results = fallback_matches
            else:
                raise

    enriched_results = [_attach_placeholder_contract(p) for p in results if isinstance(p, dict)]

    if len(parts) > 1:
        first_name = parts[0].lower()
        narrowed = [
            p for p in enriched_results
            if first_name in (p.get("firstname") or "").lower()
            or first_name in (p.get("name") or "").lower()
        ]
        if narrowed:
            return narrowed

    return enriched_results


def playerRequestByID(id: str):
    clean_id = str(id).strip()
    if not clean_id or not clean_id.isdigit():
        raise ValueError("A valid numeric player ID is required.")

    target_id = int(clean_id)
    cache_key = f"id:{target_id}"

    # Check direct ID cache entry first
    cached_player = get_cached(cache_key)
    if cached_player is not None:
        return _attach_placeholder_contract(cached_player) if cached_player else {}

    # Check existing player_profiles search cache to avoid unnecessary API calls
    cache = cache_load()
    for key, value in cache.items():
        if key.startswith("player_profiles:") and isinstance(value, list):
            for player in value:
                if isinstance(player, dict) and player.get("id") == target_id:
                    enriched = _attach_placeholder_contract(player)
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
    player_info = _attach_placeholder_contract({
        "id": p.get("id"),
        "name": p.get("name"),
        "firstname": p.get("firstname"),
        "lastname": p.get("lastname"),
        "nationality": p.get("nationality"),
        "age": p.get("age"),
        "position": p.get("position"),
        "photo": p.get("photo"),
    })
    set_cached(cache_key, player_info)
    return player_info


def normalize_position(raw_pos: str | None) -> tuple[str, str]:
    cleaned = (raw_pos or "").strip().lower()
    for key, val in POSITION_CODE_MAP.items():
        if key in cleaned:
            return val
    return ("Midfielder", "MID")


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
        if pid is None or pid in seen_ids:
            pid = int(lid) * 100000 + len(pool) + 1
        pos_full, pos_code = normalize_position(p.get("position") or p.get("pos_code"))
        if p.get("pos_code") in {"ATT", "MID", "DEF", "GK"}:
            pos_code = p["pos_code"]
            pos_full = {"ATT": "Attacker", "MID": "Midfielder", "DEF": "Defender", "GK": "Goalkeeper"}[pos_code]

        seen_ids.add(pid)
        seen_names.add(pname.lower())
        pool.append({
            "id": pid,
            "name": pname,
            "role": p.get("role") or f"{pos_full} • {lname}",
            "position": pos_full,
            "pos_code": pos_code,
            "age": int(p.get("age") or 25),
            "nationality": p.get("nationality") or lcountry,
            "photo": p.get("photo") or f"https://media.api-sports.io/football/players/{pid}.png",
            "league_id": lid,
            "league_name": lname,
            "league_country": lcountry,
            "league_label": league_label,
            "proj_pts": round(float(p.get("proj_pts") or 190.0), 1),
            "contract_value": PLACEHOLDER_PLAYER_CONTRACT_VALUE,
            "contract_label": PLACEHOLDER_PLAYER_CONTRACT_LABEL,
        })

    # Minimum counts per position in this league so even a 1-league draft with up to 16 teams never runs out
    required_by_pos = {
        "ATT": max(8, 3 * min_scale),
        "MID": max(8, 3 * min_scale),
        "DEF": max(10, 4 * min_scale),
        "GK": max(4, 1 * min_scale),
    }
    pos_templates = {
        "ATT": ("Attacker", ["Striker", "Right Winger", "Left Winger", "Centre-Forward"], 212.0),
        "MID": ("Midfielder", ["Attacking Mid", "Central Midfield", "Deep Playmaker", "Box-to-Box Mid"], 204.0),
        "DEF": ("Defender", ["Centre-Back", "Right-Back", "Left-Back", "Wing-Back"], 184.0),
        "GK": ("Goalkeeper", ["Goalkeeper", "Shot Stopper"], 175.0),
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
            pts = round(base_pts - (idx * 1.7) + ((seed_num + idx) % 5) * 0.4, 1)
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
                "contract_value": PLACEHOLDER_PLAYER_CONTRACT_VALUE,
                "contract_label": PLACEHOLDER_PLAYER_CONTRACT_LABEL,
            })
            current_pos_count += 1

    return pool


def get_league_players_pool(league_obj: dict, min_scale: int = 1) -> list[dict]:
    """Fetch and cache draftable players for a single chosen league from API-Football with fallback."""
    lid = str(league_obj.get("id") or "39").strip()
    cache_key = f"league_draft_pool_v1:{lid}"
    cached = get_cached(cache_key)
    if isinstance(cached, list) and cached:
        return ensure_balanced_league_pool(league_obj, cached, min_scale=min_scale)

    api_players: list[dict] = []
    for season in (2024, 2023, 2022):
        try:
            resp = requests.get(
                f"{BASE_URL}/players",
                headers=HEADERS,
                params={"league": lid, "season": season},
                timeout=5,
            )
            resp.raise_for_status()
            entries = resp.json().get("response", [])
            if entries:
                for idx, entry in enumerate(entries):
                    p = entry.get("player") or {}
                    stats_list = entry.get("statistics") or []
                    stat = stats_list[0] if stats_list else {}
                    games = stat.get("games") or {}
                    team_info = stat.get("team") or {}
                    goals_info = stat.get("goals") or {}
                    pos_full, pos_code = normalize_position(games.get("position"))
                    raw_rating = games.get("rating")
                    try:
                        rating_val = float(raw_rating) if raw_rating else 7.1
                    except (TypeError, ValueError):
                        rating_val = 7.1
                    goals_total = int(goals_info.get("total") or 0)
                    assists_total = int(goals_info.get("assists") or 0)
                    proj_pts = round(165.0 + rating_val * 8.0 + goals_total * 2.2 + assists_total * 1.6 - idx * 0.4, 1)
                    club_name = (team_info.get("name") or league_obj.get("name") or "").strip()
                    api_players.append({
                        "id": p.get("id"),
                        "name": p.get("name"),
                        "role": f"{pos_full} • {club_name}" if club_name else pos_full,
                        "position": pos_full,
                        "pos_code": pos_code,
                        "age": p.get("age") or 25,
                        "nationality": p.get("nationality") or league_obj.get("country") or "International",
                        "photo": p.get("photo"),
                        "proj_pts": proj_pts,
                    })
                break
        except requests.RequestException:
            break

    curated = CURATED_LEAGUE_PLAYERS.get(lid, [])
    combined_seed = [*curated, *api_players]
    balanced = ensure_balanced_league_pool(league_obj, combined_seed, min_scale=min_scale)
    set_cached(cache_key, balanced)
    return balanced


def get_draft_pool_for_chosen_leagues(chosen_leagues: list[dict], total_teams: int = 8) -> list[dict]:
    """Build the unified draft pool exclusively from the active league's chosen leagues."""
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
            if pid in seen_ids:
                pid = int(str(lg["id"])) * 1000000 + pid
                p = dict(p, id=pid)
            seen_ids.add(pid)
            combined.append(p)

    combined.sort(key=lambda item: (-float(item.get("proj_pts") or 0.0), item.get("name") or ""))
    for rank_idx, player in enumerate(combined, start=1):
        player["rank"] = rank_idx
    return combined
