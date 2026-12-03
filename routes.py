# Defines application routes and request handlers.
import requests
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_security import auth_required, current_user

from constants import (
    DEFAULT_BOT_TEAM_NAMES,
    DEFAULT_TEAM_BUDGET_MILLIONS,
    MAX_TEAM_BUDGET_MILLIONS,
    MIN_PLAYER_CONTRACT_VALUE,
    MIN_TEAM_BUDGET_MILLIONS,
)
from extensions import db
from models import League
from services.draft_service import (
    advance_bots_until_user_turn,
    build_draft_payload,
    get_open_pos_codes,
    get_or_init_draft_state,
    get_team_for_pick_index,
    get_team_remaining_budget,
    record_passed_pick_on_state,
    record_pick_on_state,
    resolve_active_league_for_draft,
    save_league_draft_state,
)
from services.football_api import (
    enrich_team_summary_with_weekly_matches,
    evaluate_league_weekly_state,
    get_draft_pool_for_chosen_leagues,
    get_first_division_leagues,
    lock_user_player_match,
    playerRequest,
)
from services.league_service import (
    build_league_teams,
    build_trade_teams_payload,
    build_user_team_view,
    finalize_team_trade,
    format_budget_millions,
    generate_league_code,
    get_user_leagues,
    load_leagues,
    manage_user_squad_player,
    normalize_chosen_leagues,
    recruit_player_to_user_team,
    resolve_user_active_league,
    save_leagues,
    update_team_customization,
)

# Public & Auth Redirect Routes:

# Handles landing page.
def landingPage():
    return render_template("index.html")


# Handles register redirect.
def register_redirect():
    return redirect(url_for("security.register"))


# Dashboard, Team & Player Scouting Routes:

# Handles index page
@auth_required()
def index():
    search_query = (request.values.get("q") or request.values.get("player_name") or "").strip()
    # This runs when a search query has been entered.
    if search_query:
        return redirect(url_for("players_page", q=search_query))

    active_league, user_leagues = resolve_user_active_league(current_user)
    team_summary = build_user_team_view(active_league)

    return render_template(
        "home.html",
        user_leagues=user_leagues,
        user_league=active_league,
        team_summary=team_summary,
        active_tab="dashboard",
    )

# Handles team page
@auth_required()
def team_page():
    active_league, user_leagues = resolve_user_active_league(current_user)
    team_summary = build_user_team_view(active_league)
    enrich_team_summary_with_weekly_matches(team_summary, active_league)
    weekly_state = team_summary.get("weekly_state") or evaluate_league_weekly_state(active_league)

    # Retrieve the user's team customization
    user_team = None

    # This runs when an active league is selected.
    if active_league:
        user_team = next(
            (team for team in active_league["teams"]
             if team.get("id") == "user"),
            None
        )

    return render_template(
        "team.html",
        user_leagues=user_leagues,
        user_league=active_league,
        team_summary=team_summary,
        weekly_state=weekly_state,
        user_team=user_team,
        active_tab="team",
    )

# Handles players page
@auth_required()
def players_page():
    active_league, user_leagues = resolve_user_active_league(current_user)
    team_summary = build_user_team_view(active_league)

    search_query = (request.values.get("q") or request.values.get("player_name") or "").strip()
    players = []
    search_error = None

    chosen_lids = active_league.get("eligible_league_ids") if active_league else None

    # This runs when a search query has been entered.
    if search_query:
        try:
            players = playerRequest(search_query, chosen_league_ids=chosen_lids)
        except ValueError as err:
            search_error = str(err)
        except requests.RequestException:
            search_error = "Unable to reach the player database right now. Please try again."

    return render_template(
        "players.html",
        players=players,
        search_query=search_query,
        search_error=search_error,
        user_leagues=user_leagues,
        user_league=active_league,
        team_summary=team_summary,
        active_tab="players",
    )

# Handles api player search
@auth_required()
def api_player_search():
    search_query = (request.args.get("q") or "").strip()
    # This runs when no search query has been entered.
    if not search_query:
        return jsonify({"error": "Please enter a player name to search.", "players": []}), 400
    active_league, _ = resolve_user_active_league(current_user)
    chosen_lids = active_league.get("eligible_league_ids") if active_league else None
    try:
        players = playerRequest(search_query, chosen_league_ids=chosen_lids)
        return jsonify({"query": search_query, "players": players, "count": len(players)})
    except ValueError as err:
        return jsonify({"error": str(err), "players": []}), 400
    except requests.RequestException:
        return jsonify({"error": "Unable to reach the API-Football service right now.", "players": []}), 502


# Handles api recruit player
@auth_required()
def api_recruit_player():
    active_league, _ = resolve_user_active_league(current_user)
    payload = request.get_json(silent=True) or {}
    requested_code = str(payload.get("league_code") or (active_league.get("code") if active_league else "")).strip()
    raw_player = payload.get("player")

    if not requested_code:
        return jsonify({"error": "Please create or select an active league before recruiting players."}), 400

    result, err_msg = recruit_player_to_user_team(requested_code, current_user, raw_player)
    # This runs when an error message.
    if err_msg:
        refreshed_league, _ = resolve_user_active_league(current_user)
        return jsonify({
            "error": err_msg,
            "team_summary": build_user_team_view(refreshed_league),
        }), 400

    return jsonify(result)

# Handles api lock player match
@auth_required()
def api_lock_player_match():
    active_league, _ = resolve_user_active_league(current_user)
    payload = request.get_json(silent=True) or {}
    requested_code = str(payload.get("league_code") or (active_league.get("code") if active_league else "")).strip()
    raw_pid = payload.get("player_id")
    match_key = str(payload.get("match_key") or "").strip()

    if not requested_code:
        return jsonify({"error": "No active league selected."}), 400
    # This runs when a player identifier is missing or empty.
    if raw_pid is None or not match_key:
        return jsonify({"error": "Missing player or match selection."}), 400

    try:
        target_pid = int(raw_pid)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid player ID."}), 400

    result, err_msg = lock_user_player_match(requested_code, current_user, target_pid, match_key)
    # This runs when an error message.
    if err_msg:
        return jsonify({"error": err_msg}), 400
    return jsonify(result)

# Handles api manage squad player
@auth_required()
def api_manage_squad_player():
    active_league, _ = resolve_user_active_league(current_user)
    payload = request.get_json(silent=True) or {}
    requested_code = str(payload.get("league_code") or (active_league.get("code") if active_league else "")).strip()
    raw_pid = payload.get("player_id")
    action = str(payload.get("action") or "").strip().lower()
    slot_name = str(payload.get("slot") or "").strip() or None

    if not requested_code:
        return jsonify({"error": "No active league selected."}), 400
    # This runs when a player identifier is missing or empty.
    if raw_pid is None or not action:
        return jsonify({"error": "Missing player or action selection."}), 400

    try:
        target_pid = int(raw_pid)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid player ID."}), 400

    result, err_msg = manage_user_squad_player(
        requested_code,
        current_user,
        target_pid,
        action,
        source_slot_name=slot_name,
    )
    # This runs when an error message.
    if err_msg:
        return jsonify({"error": err_msg}), 400
    return jsonify(result)


# League Management Routes

# Handles leagues page
@auth_required()
def leagues_page():
    active_league, user_leagues = resolve_user_active_league(current_user)
    league_cards = []
    for lg in user_leagues:
        ts = build_user_team_view(lg)
        ws = evaluate_league_weekly_state(lg)
        league_cards.append({
            "league": lg,
            "is_active": bool(active_league and str(lg["code"]) == str(active_league["code"])),
            "team_summary": ts,
            "weekly_state": ws,
        })

    return render_template(
        "leagues.html",
        user_leagues=user_leagues,
        user_league=active_league,
        league_cards=league_cards,
        active_tab="leagues",
    )

# Handles which league should be active
@auth_required()
def select_league(league_code):
    user_leagues = get_user_leagues(current_user)
    chosen = next((lg for lg in user_leagues if str(lg["code"]) == str(league_code)), None)
    # This runs when chosen.
    if chosen:
        session["active_league_code"] = chosen["code"]
        session.pop("league_config", None)
        flash(f"Switched active league to {chosen['name']}.", "info")
    else:
        flash("Could not find that league under your account.", "error")

    next_page = (request.form.get("next") or request.args.get("next") or "").strip().lower()
    # This runs when next page equals 'draft'.
    if next_page == "draft":
        return redirect(url_for("draftRoom"))
    if next_page == "team":
        return redirect(url_for("team_page"))
    # This runs when next page equals 'leagues'.
    if next_page == "leagues":
        return redirect(url_for("leagues_page"))
    # This runs when next page equals 'players'.
    if next_page == "players":
        return redirect(url_for("players_page"))
    # This runs when next page equals 'trade'.
    if next_page == "trade":
        return redirect(url_for("trade"))
    return redirect(url_for("index"))

# Handles new league creation
@auth_required()
def new_league():
    available_leagues = get_first_division_leagues()
    league_lookup = {league["id"]: league for league in available_leagues}
    bot_count = 7
    team_budget_millions = DEFAULT_TEAM_BUDGET_MILLIONS
    selected_league_ids = ["39"] if "39" in league_lookup else [available_leagues[0]["id"]]
    league_name = ""
    user_team_name = ""
    bot_team_names = list(DEFAULT_BOT_TEAM_NAMES)

    # This runs when request.method equals 'post'.
    if request.method == "POST":
        league_name = (request.form.get("league_name") or "").strip()
        user_team_name = (request.form.get("user_team_name") or "").strip()
        raw_bot_count = (request.form.get("bot_count") or "").strip()
        raw_budget_millions = (request.form.get("team_budget_millions") or "").strip()
        raw_bot_team_names = request.form.getlist("bot_team_names")
        submitted_leagues = request.form.getlist("leagues")
        dropdown_fallback = (request.form.get("league_dropdown") or "").strip()
        if not submitted_leagues and dropdown_fallback:
            submitted_leagues = [dropdown_fallback]

        # Deduplicate while preserving order and filtering to valid league IDs
        valid_selected_ids = []
        for lid in submitted_leagues:
            if lid in league_lookup and lid not in valid_selected_ids:
                valid_selected_ids.append(lid)

        errors = []
        if not league_name:
            errors.append("Please enter a name for your league.")
        # This runs when the number of league name is greater than 100.
        elif len(league_name) > 100:
            errors.append("League name must be 100 characters or fewer.")

        if not user_team_name:
            errors.append("Please enter a name for your team.")
        # This runs when the number of user team name is greater than 100.
        elif len(user_team_name) > 100:
            errors.append("Your team name must be 100 characters or fewer.")

        try:
            bot_count_val = int(raw_bot_count)
            if not (1 <= bot_count_val <= 15):
                errors.append("Number of bots must be between 1 and 15.")
            else:
                bot_count = bot_count_val
        except ValueError:
            errors.append("Please enter a valid number of bots between 1 and 15.")

        # This runs when raw budget millions.
        if raw_budget_millions:
            try:
                budget_val = int(round(float(raw_budget_millions)))
                if not (MIN_TEAM_BUDGET_MILLIONS <= budget_val <= MAX_TEAM_BUDGET_MILLIONS):
                    errors.append(
                        f"Team max budget must be between ${MIN_TEAM_BUDGET_MILLIONS}M and ${MAX_TEAM_BUDGET_MILLIONS}M."
                    )
                else:
                    team_budget_millions = budget_val
            except ValueError:
                errors.append(
                    f"Please enter a valid team budget in millions (between {MIN_TEAM_BUDGET_MILLIONS} and {MAX_TEAM_BUDGET_MILLIONS})."
                )

        # Collect and validate names for every bot team
        cleaned_bot_names = []
        for i in range(bot_count):
            default_name = DEFAULT_BOT_TEAM_NAMES[i % len(DEFAULT_BOT_TEAM_NAMES)]
            val = ""
            # This runs when i is less than the number of raw bot team names.
            if i < len(raw_bot_team_names):
                val = (raw_bot_team_names[i] or "").strip()
            if not val:
                val = (request.form.get(f"bot_team_name_{i + 1}") or "").strip()
            cleaned_bot_names.append(val or default_name)

        bot_team_names = cleaned_bot_names
        # This runs when any((the number of name is greater than 100 for name is included in bot team names)).
        if any(len(name) > 100 for name in bot_team_names):
            errors.append("Each bot team name must be 100 characters or fewer.")

        if not valid_selected_ids:
            errors.append("Please select at least one league from the dropdown list.")
        else:
            selected_league_ids = valid_selected_ids

        # This runs when errors.
        if errors:
            for err in errors:
                flash(err, "error")
            return render_template(
                "newLeague.html",
                available_leagues=available_leagues,
                bot_count=bot_count,
                team_budget_millions=team_budget_millions,
                selected_league_ids=selected_league_ids,
                league_name=league_name,
                user_team_name=user_team_name,
                bot_team_names=bot_team_names,
                default_bot_team_names=DEFAULT_BOT_TEAM_NAMES,
                active_tab="leagues",
            )

        team_budget = team_budget_millions * 1_000_000
        selected_leagues = normalize_chosen_leagues([league_lookup[lid] for lid in valid_selected_ids])
        all_leagues = load_leagues()
        league_code = generate_league_code(all_leagues.keys())
        teams = build_league_teams(
            user_team_name,
            bot_team_names,
            current_user.username,
            selected_leagues,
            team_budget=team_budget,
        )

        db_league = League(
            code=league_code,
            name=league_name,
            number_of_bots=bot_count,
            team_budget=team_budget,
            user_team_name=user_team_name,
            bot_team_names=bot_team_names,
            teams=teams,
            football_leagues=selected_leagues,
            creator_id=current_user.id,
        )
        db.session.add(db_league)
        db.session.commit()

        league_settings = {
            "id": db_league.id,
            "code": league_code,
            "name": db_league.name,
            "creator_id": current_user.id,
            "creator_username": current_user.username,
            "bot_count": bot_count,
            "team_budget": team_budget,
            "team_budget_millions": team_budget_millions,
            "team_budget_label": format_budget_millions(team_budget),
            "user_team_name": user_team_name,
            "bot_team_names": bot_team_names,
            "team_names": [user_team_name, *bot_team_names],
            "teams": teams,
            "leagues": selected_leagues,
            "eligible_league_ids": [lg["id"] for lg in selected_leagues],
            "draft_state": None,
        }
        all_leagues[league_code] = league_settings
        save_leagues(all_leagues)

        session["active_league_code"] = league_code
        session.pop("league_config", None)
        flash(
            f'"{league_name}" created. Your club "{user_team_name}" is ready with a {format_budget_millions(team_budget)} budget.',
            "info",
        )
        return redirect(url_for("leagues_page"))

    return render_template(
        "newLeague.html",
        available_leagues=available_leagues,
        bot_count=bot_count,
        team_budget_millions=team_budget_millions,
        selected_league_ids=selected_league_ids,
        league_name=league_name,
        user_team_name=user_team_name,
        bot_team_names=bot_team_names,
        default_bot_team_names=DEFAULT_BOT_TEAM_NAMES,
        active_tab="leagues",
    )


# Draft Room & Draft API Routes:

# Handles draft room page
def draftRoom():
    active_league, user_leagues = resolve_active_league_for_draft()
    chosen_leagues = active_league["leagues"]
    total_teams = len(active_league["teams"])
    player_pool = get_draft_pool_for_chosen_leagues(chosen_leagues, total_teams=total_teams)
    draft_state = get_or_init_draft_state(active_league, player_pool)
    draft_payload = build_draft_payload(active_league, draft_state, player_pool)

    return render_template(
        "draftRoom.html",
        user_league=active_league,
        user_leagues=user_leagues,
        chosen_leagues=chosen_leagues,
        draft_payload=draft_payload,
    )


# Handles api draft pick action
def api_draft_pick():
    active_league, _ = resolve_active_league_for_draft()
    chosen_leagues = active_league["leagues"]
    total_teams = len(active_league["teams"])
    player_pool = get_draft_pool_for_chosen_leagues(chosen_leagues, total_teams=total_teams)
    draft_state = get_or_init_draft_state(active_league, player_pool)

    # This runs when the draft state.get('is complete').
    if draft_state.get("is_complete"):
        return jsonify({"error": "The draft is already complete.", "draft": build_draft_payload(active_league, draft_state, player_pool)}), 400

    payload = request.get_json(silent=True) or {}
    auto_best = bool(payload.get("auto"))
    pass_pick = bool(payload.get("pass_pick"))
    requested_player_id = payload.get("player_id")

    round_1_order = draft_state["round_1_order"]
    curr_idx = draft_state["current_pick_index"]
    round_num, pick_in_round, pick_label, on_clock_team = get_team_for_pick_index(round_1_order, curr_idx)

    if not on_clock_team.get("is_user"):
        advance_bots_until_user_turn(draft_state, player_pool, chosen_leagues)
        save_league_draft_state(str(active_league.get("code") or ""), draft_state)
        return jsonify({"draft": build_draft_payload(active_league, draft_state, player_pool)})

    # This runs when pass pick.
    if pass_pick:
        record_passed_pick_on_state(
            draft_state,
            on_clock_team,
            round_num,
            pick_in_round,
            pick_label,
            pass_reason="Passed (Saved Budget)",
        )
        bot_picks = advance_bots_until_user_turn(draft_state, player_pool, chosen_leagues)
        save_league_draft_state(str(active_league.get("code") or ""), draft_state)
        return jsonify({
            "passed_pick": True,
            "bot_picks": bot_picks,
            "draft": build_draft_payload(active_league, draft_state, player_pool),
        })

    drafted_ids = {pk["player"]["id"] for pk in draft_state["picks"] if isinstance(pk.get("player"), dict)}
    available_players = [p for p in player_pool if p["id"] not in drafted_ids]
    user_roster = draft_state["rosters"].get("user", [])
    open_positions = get_open_pos_codes(user_roster)
    user_rem_budget = get_team_remaining_budget(draft_state, on_clock_team)

    allowed_league_ids = set(str(lid) for lid in on_clock_team.get("eligible_league_ids") or draft_state["chosen_league_ids"])

    selected_player = None
    if auto_best:
        eligible_open_players = [
            p for p in available_players
            if str(p.get("league_id")) in allowed_league_ids
            and p.get("pos_code") in open_positions
        ]
        selected_player = next(
            (
                p for p in eligible_open_players
                if int(p.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE) <= user_rem_budget
            ),
            None,
        )
        if not selected_player and eligible_open_players:
            record_passed_pick_on_state(
                draft_state,
                on_clock_team,
                round_num,
                pick_in_round,
                pick_label,
                pass_reason="Budget Cap Reached",
            )
            bot_picks = advance_bots_until_user_turn(draft_state, player_pool, chosen_leagues)
            save_league_draft_state(str(active_league.get("code") or ""), draft_state)
            return jsonify({
                "passed_pick": True,
                "bot_picks": bot_picks,
                "draft": build_draft_payload(active_league, draft_state, player_pool),
            })
    # This runs when requested player id is available.
    elif requested_player_id is not None:
        try:
            target_pid = int(requested_player_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid player ID."}), 400
        selected_player = next((p for p in available_players if int(p["id"]) == target_pid), None)

    if not selected_player:
        return jsonify({"error": "That player is no longer available in your league's chosen player pool."}), 400

    if str(selected_player.get("league_id")) not in allowed_league_ids:
        return jsonify({"error": "You can only draft players from the chosen leagues configured during league creation."}), 400

    if selected_player.get("pos_code") not in open_positions:
        return jsonify({
            "error": f"All {selected_player.get('pos_code')} slots on your Starting XI roster are already full. Please draft an open position ({', '.join(sorted(open_positions))})."
        }), 400

    player_cost = int(selected_player.get("contract_value") or MIN_PLAYER_CONTRACT_VALUE)
    if user_rem_budget < player_cost:
        return jsonify({
            "error": f"Insufficient available budget to recruit {selected_player.get('name')}: {format_budget_millions(user_rem_budget)} left, {format_budget_millions(player_cost)} contract required."
        }), 400

    record_pick_on_state(draft_state, on_clock_team, selected_player, round_num, pick_in_round, pick_label)
    bot_picks = advance_bots_until_user_turn(draft_state, player_pool, chosen_leagues)
    save_league_draft_state(str(active_league.get("code") or ""), draft_state)

    return jsonify({
        "picked_player": selected_player,
        "bot_picks": bot_picks,
        "draft": build_draft_payload(active_league, draft_state, player_pool),
    })


# Handles api draft reset.
def api_draft_reset():
    active_league, _ = resolve_active_league_for_draft()
    chosen_leagues = active_league["leagues"]
    total_teams = len(active_league["teams"])
    player_pool = get_draft_pool_for_chosen_leagues(chosen_leagues, total_teams=total_teams)
    draft_state = get_or_init_draft_state(active_league, player_pool, force_reset=True)
    return jsonify({
        "draft": build_draft_payload(active_league, draft_state, player_pool),
    })

# Handles the trade page
@auth_required()
def trade():
    active_league, user_leagues = resolve_user_active_league(current_user)
    team_summary = build_user_team_view(active_league)
    trade_teams = build_trade_teams_payload(active_league)
    user_team = next((tm for tm in trade_teams if tm.get("is_user")), None)

    return render_template(
        "trade.html",
        user_leagues=user_leagues,
        user_league=active_league,
        team_summary=team_summary,
        trade_teams=trade_teams,
        user_team=user_team,
        active_tab="trade",
    )


@auth_required()
# Handles api finalize trade.
def api_finalize_trade():
    active_league, _ = resolve_user_active_league(current_user)
    payload = request.get_json(silent=True) or {}
    requested_code = str(payload.get("league_code") or (active_league.get("code") if active_league else "")).strip()
    if not requested_code:
        return jsonify({"error": "Please select an active league first."}), 400

    partner_team_id = str(payload.get("partner_team_id") or "").strip()
    left_player_ids = payload.get("left_player_ids")
    right_player_ids = payload.get("right_player_ids")
    # on the right side selection has the expected list format.
    if not isinstance(left_player_ids, list) or not isinstance(right_player_ids, list):
        return jsonify({"error": "Invalid trade player selection."}), 400

    result, err_msg = finalize_team_trade(
        requested_code,
        current_user,
        partner_team_id,
        left_player_ids,
        right_player_ids,
    )
    # This runs when an error message occurs
    if err_msg:
        refreshed_league, _ = resolve_user_active_league(current_user)
        return jsonify({
            "error": err_msg,
            "trade_teams": build_trade_teams_payload(refreshed_league),
        }), 400

    finalized_code = str(result.get("league_code") or requested_code)
    session["active_league_code"] = finalized_code
    session.pop("league_config", None)
    flash(result.get("message") or "Trade finalized! Your updated squad is ready.", "info")
    result["redirect_url"] = url_for("team_page")
    return jsonify(result)


# Handles page not found.
def page_not_found(error):
    return render_template("404.html"), 404

# Handles privacy policy.
def privacy_policy():
    return render_template("privacy.html")


# Handles terms of service.
def terms_of_service():
    return render_template("terms.html")

@auth_required()
# Handles customize team.
def customize_team():

    league_code = request.form.get("league_code", "")
    new_name = request.form.get("team_name", "")
    new_color = request.form.get("logo_color", "")

    error = update_team_customization(
        league_code,
        current_user,
        new_name,
        new_color
    )

    # This runs when error.
    if error:
        flash(error, "error")
    else:
        flash("Team customization updated successfully!", "info")

    return redirect(url_for("team_page", league=league_code))

# Route Registration

# Handles register routes.
def register_routes(app: Flask) -> None:
    """Attach all application URL rules to the Flask app instance."""
    # Public & Auth Redirects
    app.add_url_rule("/", view_func=landingPage)
    app.add_url_rule("/register", view_func=register_redirect)
    app.add_url_rule("/privacy", view_func=privacy_policy)
    app.add_url_rule("/terms", view_func=terms_of_service)
    app.add_url_rule("/team/customize", view_func=customize_team, methods=["POST"]
)

    # Dashboard, Team & Player Scouting
    app.add_url_rule("/home", view_func=index, methods=["GET", "POST"])
    app.add_url_rule("/team", view_func=team_page)
    app.add_url_rule("/api/team/lock-match", view_func=api_lock_player_match, methods=["POST"])
    app.add_url_rule("/api/team/manage-player", view_func=api_manage_squad_player, methods=["POST"])
    app.add_url_rule("/players", view_func=players_page, methods=["GET", "POST"])
    app.add_url_rule("/api/players/search", view_func=api_player_search)
    app.add_url_rule("/api/players/recruit", view_func=api_recruit_player, methods=["POST"])
    app.add_url_rule("/trade", view_func=trade)
    app.add_url_rule("/api/trade/finalize", view_func=api_finalize_trade, methods=["POST"])

    # League Management
    app.add_url_rule("/leagues", view_func=leagues_page)
    app.add_url_rule("/new-league", view_func=new_league, methods=["GET", "POST"])
    app.add_url_rule("/leagues/select/<league_code>", view_func=select_league, methods=["POST"])

    # Draft Room & Draft API
    app.add_url_rule("/draft-room", view_func=draftRoom)
    app.add_url_rule("/api/draft/pick", view_func=api_draft_pick, methods=["POST"])
    app.add_url_rule("/api/draft/reset", view_func=api_draft_reset, methods=["POST"])

    # Error Handlers
    app.register_error_handler(404, page_not_found)
