import os
import json
import secrets
import unicodedata
import requests
import re
from sqlalchemy import inspect, text

from dotenv import load_dotenv

from flask import (
    Flask,
    render_template,
    redirect,
    url_for,
    request,
    jsonify,
    flash,
    session
)
from flask_sqlalchemy import SQLAlchemy

from flask_security import (
    Security,
    SQLAlchemyUserDatastore,
    auth_required,
    current_user,
    UserMixin,
    RoleMixin
)

from flask_wtf.csrf import CSRFProtect


# LOAD ENVIRONMENT VARIABLES

load_dotenv()

app = Flask(__name__)


# CONFIGURATIONS FOR FLASK SECURITY

if not os.environ.get('SECRET_KEY') or not os.environ.get('SECURITY_PASSWORD_SALT'):
    raise RuntimeError(
        "Missing SECRET_KEY or SECURITY_PASSWORD_SALT environment variables. ")

# Configurations for API calling
API_KEY = os.environ.get("API_FOOTBALL_KEY")
if not API_KEY:
    raise RuntimeError("API_FOOTBALL_KEY is missing. Check your .env file.")

BASE_URL = "https://v3.football.api-sports.io"
HEADERS = {
    "x-apisports-key": API_KEY
}

app.config['SECRET_KEY'] = os.environ['SECRET_KEY']

app.config['SECURITY_USERNAME_ENABLE'] = True
app.config['SECURITY_USERNAME_REQUIRED'] = True

app.config['SECURITY_PASSWORD_SALT'] = os.environ['SECURITY_PASSWORD_SALT']
app.config['SECURITY_PASSWORD_HASH'] = 'bcrypt'

app.config['SECURITY_RECOVERABLE'] = False

app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get(
    'DATABASE_URL',
    'sqlite:///app.db'
)

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False


# FLASK SECURITY CONFIGURATION

app.config['SECURITY_REGISTERABLE'] = True

app.config['SECURITY_SEND_REGISTER_EMAIL'] = False

app.config['SECURITY_EMAIL_VALIDATOR_ARGS'] = {
    'check_deliverability': False
}


# Security URLs

app.config['SECURITY_LOGIN_URL'] = '/login'
app.config['SECURITY_REGISTER_URL'] = '/signup'
app.config['SECURITY_LOGOUT_URL'] = '/logout'


# Security templates

app.config['SECURITY_LOGIN_USER_TEMPLATE'] = 'login.html'
app.config['SECURITY_REGISTER_USER_TEMPLATE'] = 'signup.html'


# Redirects

app.config['SECURITY_POST_LOGIN_VIEW'] = '/home'

app.config['SECURITY_POST_LOGOUT_VIEW'] = '/'

app.config['SECURITY_POST_REGISTER_VIEW'] = '/new-league'

app.config['SECURITY_UNAUTHORIZED_VIEW'] = '/'


# DATABASE INITIALIZATION

db = SQLAlchemy(app)


# DATABASE MODELS
roles_users = db.Table(
    'roles_users',

    db.Column(
        'user_id',
        db.Integer(),
        db.ForeignKey('user.id')
    ),

    db.Column(
        'role_id',
        db.Integer(),
        db.ForeignKey('role.id')
    )
)


# ROLE MODEL

class Role(db.Model, RoleMixin):

    id = db.Column(
        db.Integer(),
        primary_key=True
    )

    name = db.Column(
        db.String(80),
        unique=True,
        nullable=False
    )

    description = db.Column(
        db.String(255)
    )

    users = db.relationship(
        'User',
        secondary=roles_users,
        back_populates='roles'
    )


# USER MODEL

class User(db.Model, UserMixin):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    email = db.Column(
        db.String(255),
        unique=True,
        nullable=False
    )

    username = db.Column(
        db.String(255),
        unique=True,
        nullable=False
    )

    password = db.Column(
        db.String(255),
        nullable=True
    )

    active = db.Column(
        db.Boolean(),
        nullable=False
    )

    fs_uniquifier = db.Column(
        db.String(64),
        unique=True,
        nullable=False
    )

    roles = db.relationship(
        'Role',
        secondary=roles_users,
        back_populates='users'
    )

    # Relationship between User and League

    leagues = db.relationship(
        'League',
        back_populates='creator'
    )

    # Relationship between User and Team

    teams = db.relationship(
        'Team',
        back_populates='owner'
    )


# LEAGUE MODEL

class League(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    code = db.Column(
        db.String(20),
        nullable=True
    )

    name = db.Column(
        db.String(100),
        nullable=False
    )

    number_of_bots = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )

    user_team_name = db.Column(
        db.String(100),
        nullable=True
    )

    bot_team_names = db.Column(
        db.JSON,
        nullable=True
    )

    teams_data = db.Column(
        "teams",
        db.JSON,
        nullable=True
    )

    football_leagues = db.Column(
        db.JSON,
        nullable=False
    )

    creator_id = db.Column(
        db.Integer,
        db.ForeignKey('user.id'),
        nullable=False
    )

    creator = db.relationship(
        'User',
        back_populates='leagues'
    )

    # Relationship between League and Team

    teams = db.relationship(
        'Team',
        back_populates='league'
    )


# ==================================================
# TEAM MODEL
# ==================================================

class Team(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    name = db.Column(
        db.String(100),
        nullable=False
    )

    league_id = db.Column(
        db.Integer,
        db.ForeignKey('league.id'),
        nullable=False
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey('user.id'),
        nullable=True
    )

    is_bot = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    logo_color = db.Column(
        db.String(7),
        nullable=False,
        default="#2997ff"
    )

    league = db.relationship(
        'League',
        back_populates='teams'
    )

    owner = db.relationship(
        'User',
        back_populates='teams'
    )

# FLASK SECURITY INITIALIZATION

user_datastore = SQLAlchemyUserDatastore(
    db,
    User,
    Role
)

security = Security(
    app,
    user_datastore
)


# CSRF PROTECTION

csrf = CSRFProtect(app)


# ==================================================
# CREATE AND UPDATE DATABASE TABLES
# ==================================================

def ensure_database_schema():

    if db.engine.dialect.name != "sqlite":
        return

    inspector = inspect(db.engine)

    # Check existing League columns
    league_columns = [
        column["name"]
        for column in inspector.get_columns("league")
    ]

    # League migrations
    migrations = [
        ("code", "VARCHAR(20)"),
        ("user_team_name", "VARCHAR(100)"),
        ("bot_team_names", "JSON"),
        ("teams", "JSON")
    ]

    for column_name, column_type in migrations:

        if column_name not in league_columns:

            db.session.execute(
                text(
                    f"ALTER TABLE league "
                    f"ADD COLUMN {column_name} {column_type}"
                )
            )

    # Check existing Team columns
    team_columns = [
        column["name"]
        for column in inspector.get_columns("team")
    ]

    # Team logo color migration
    if "logo_color" not in team_columns:

        db.session.execute(
            text(
                "ALTER TABLE team "
                "ADD COLUMN logo_color VARCHAR(7) "
                "NOT NULL DEFAULT '#2997ff'"
            )
        )

    db.session.commit()

    print("Database schema is up to date.")


with app.app_context():

    db.create_all()

    ensure_database_schema()


# LANDING PAGE

@app.route('/')
def landingPage():

    return render_template('index.html')


# REGISTER REDIRECT

@app.route('/register')
def register_redirect():


    return redirect(
        url_for('security.register')
    )

FIRST_DIVISION_LEAGUE_IDS_BY_COUNTRY = {
    "Albania": 310,              # Superliga
    "Algeria": 186,              # Ligue 1
    "Andorra": 312,              # 1a Divisió
    "Argentina": 128,            # Liga Profesional Argentina
    "Armenia": 342,              # Premier League
    "Australia": 188,            # A-League
    "Austria": 218,              # Bundesliga
    "Azerbaijan": 419,           # Premyer Liqa
    "Belarus": 116,              # Premier League
    "Belgium": 144,              # Jupiler Pro League
    "Bhutan": 1031,              # Premier League
    "Bolivia": 344,              # Primera División
    "Bosnia": 315,               # Premijer Liga
    "Brazil": 71,                # Serie A
    "Bulgaria": 172,             # First League
    "Cameroon": 411,             # Elite One
    "Canada": 479,               # Canadian Premier League
    "Chile": 265,                # Primera División
    "China": 169,                # Super League
    "Colombia": 239,             # Primera A
    "Costa-Rica": 162,           # Primera División
    "Croatia": 210,              # HNL
    "Cyprus": 318,               # 1. Division
    "Czech-Republic": 345,       # Czech Liga
    "Denmark": 119,              # Superliga
    "Ecuador": 242,              # Liga Pro
    "Egypt": 233,                # Premier League
    "El-Salvador": 370,          # Primera Division
    "England": 39,               # Premier League
    "Estonia": 329,              # Meistriliiga
    "Faroe-Islands": 367,        # Meistaradeildin
    "Finland": 244,              # Veikkausliiga
    "France": 61,                # Ligue 1
    "Georgia": 327,              # Erovnuli Liga
    "Germany": 78,               # Bundesliga
    "Ghana": 570,                # Premier League
    "Greece": 197,               # Super League 1
    "Guatemala": 339,            # Liga Nacional
    "Hong-Kong": 380,            # Premier League
    "Hungary": 271,              # NB I
    "Iceland": 164,              # Úrvalsdeild
    "India": 323,                # Indian Super League
    "Indonesia": 274,            # Liga 1
    "Iran": 290,                 # Persian Gulf Pro League
    "Ireland": 357,              # Premier Division
    "Israel": 383,               # Ligat Ha'al
    "Italy": 135,                # Serie A
    "Japan": 98,                 # J1 League
    "Kazakhstan": 389,           # Premier League
    "Kenya": 276,                # FKF Premier League
    "Kosovo": 664,               # Superliga
    "Kuwait": 330,               # Premier League
    "Latvia": 365,               # Virsliga
    "Lithuania": 362,            # A Lyga
    "Macedonia": 371,            # First League
    "Malaysia": 278,             # Super League
    "Malta": 393,                # Premier League
    "Mexico": 262,               # Liga MX
    "Moldova": 394,              # Super Liga
    "Mongolia": 764,             # Premier League
    "Montenegro": 355,           # First League
    "Morocco": 200,              # Botola Pro
    "Netherlands": 88,           # Eredivisie
    "New-Zealand": 955,          # National League - National
    "Nicaragua": 396,            # Primera Division
    "Northern-Ireland": 408,     # Premiership
    "Norway": 103,               # Eliteserien
    "Paraguay": 250,             # Division Profesional - Apertura
    "Peru": 281,                 # Primera División
    "Philippines": 765,          # PFL
    "Poland": 106,               # Ekstraklasa
    "Portugal": 94,              # Primeira Liga
    "Qatar": 305,                # Stars League
    "Romania": 283,              # Liga I
    "Russia": 235,               # Premier League
    "Saudi-Arabia": 307,         # Pro League
    "Scotland": 179,             # Premiership
    "Serbia": 286,               # Super Liga
    "Singapore": 368,            # Premier League
    "Slovakia": 332,             # Super Liga
    "Slovenia": 373,             # 1. SNL
    "South-Africa": 288,         # Premier Soccer League
    "South-Korea": 292,          # K League 1
    "Spain": 140,                # La Liga
    "Sweden": 113,               # Allsvenskan
    "Switzerland": 207,          # Super League
    "Thailand": 296,             # Thai League 1
    "Tunisia": 202,              # Ligue 1
    "Turkey": 203,               # Süper Lig
    "Turkmenistan": 636,         # Ýokary Liga
    "USA": 253,                  # Major League Soccer
    "Ukraine": 333,              # Premier League
    "United-Arab-Emirates": 301, # Pro League
    "Uruguay": 268,              # Primera División
    "Uzbekistan": 369,           # Super League
    "Venezuela": 299,            # Primera División
    "Vietnam": 340,              # V.League 1
    "Wales": 110,                # Premier League
}

MULTI_COUNTRY_NAMES = {"world", "europe", "africa", "asia", "north-america", "south-america", "oceania"}

FALLBACK_FIRST_DIVISION_LEAGUES = [
    {"id": "78", "name": "Bundesliga", "country": "Germany", "players_pool": "First Division • All Bundesliga Squads"},
    {"id": "88", "name": "Eredivisie", "country": "Netherlands", "players_pool": "First Division • All Eredivisie Squads"},
    {"id": "140", "name": "La Liga", "country": "Spain", "players_pool": "First Division • All La Liga Squads"},
    {"id": "262", "name": "Liga MX", "country": "Mexico", "players_pool": "First Division • All Liga MX Squads"},
    {"id": "61", "name": "Ligue 1", "country": "France", "players_pool": "First Division • All Ligue 1 Squads"},
    {"id": "253", "name": "Major League Soccer", "country": "USA", "players_pool": "First Division • All Major League Soccer Squads"},
    {"id": "39", "name": "Premier League", "country": "England", "players_pool": "First Division • All Premier League Squads"},
    {"id": "94", "name": "Primeira Liga", "country": "Portugal", "players_pool": "First Division • All Primeira Liga Squads"},
    {"id": "135", "name": "Serie A", "country": "Italy", "players_pool": "First Division • All Serie A Squads"},
]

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
            timeout=15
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
                None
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
                "players_pool": f"First Division • All {l_name} Squads"
            })

    if not first_division_leagues:
        return sorted(FALLBACK_FIRST_DIVISION_LEAGUES, key=_league_sort_key)

    first_division_leagues.sort(key=_league_sort_key)
    set_cached(cache_key, first_division_leagues)
    return first_division_leagues


LEAGUES_FILE = "leagues.json"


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


DEFAULT_BOT_TEAM_NAMES = [
    "Apex United AI",
    "Real Tacticians AI",
    "Nordic Press AI",
    "Bayern Engine AI",
    "Milano LowBlock AI",
    "Paris Counter AI",
    "Catalan Tiki AI",
    "Lisbon Sporting AI",
    "Amsterdam Total AI",
    "Dortmund Tempo AI",
    "Madrid Galactico AI",
    "London North AI",
    "Mersey Red AI",
    "Turin Zebra AI",
    "Rio Samba AI",
]


def build_league_teams(user_team_name: str, bot_team_names: list[str], creator_username: str = "Manager") -> list[dict]:
    teams = [
        {
            "id": "user",
            "name": user_team_name,
            "is_user": True,
            "manager": f"@{creator_username}",
            "slot": 1,
        }
    ]
    for idx, b_name in enumerate(bot_team_names, start=1):
        teams.append({
            "id": f"bot_{idx}",
            "name": b_name,
            "is_user": False,
            "manager": f"Bot #{idx}",
            "slot": idx + 1,
        })
    return teams


def get_user_leagues(user) -> list[dict]:

    if not user or not getattr(user, "is_authenticated", False):
        return []

    db_leagues = (
        League.query.filter_by(creator_id=user.id)
        .order_by(League.id.desc())
        .all()
    )

    existing_codes = {
        str(code)
        for (code,) in db.session.query(League.code).all()
        if code
    }

    user_leagues = []

    for league in db_leagues:

        # Generate a code for older leagues
        if not league.code:

            league.code = generate_league_code(existing_codes)
            existing_codes.add(league.code)

        # Find the human team
        human_team = Team.query.filter_by(
            league_id=league.id,
            user_id=user.id,
            is_bot=False
        ).first()

        # Create the human team if missing
        if human_team is None:

            human_team = Team(
                name=league.user_team_name or f"{user.username} FC",
                league_id=league.id,
                user_id=user.id,
                is_bot=False
            )

            db.session.add(human_team)

        # Retrieve bot teams
        bot_teams = Team.query.filter_by(
            league_id=league.id,
            is_bot=True
        ).order_by(Team.id).all()

        # Create missing bot teams for older leagues
        saved_bot_names = league.bot_team_names or []

        for i in range(len(bot_teams), league.number_of_bots):

            if i < len(saved_bot_names):
                bot_name = saved_bot_names[i]
            else:
                bot_name = DEFAULT_BOT_TEAM_NAMES[
                    i % len(DEFAULT_BOT_TEAM_NAMES)
                ]

            bot_team = Team(
                name=bot_name,
                league_id=league.id,
                user_id=None,
                is_bot=True
            )

            db.session.add(bot_team)
            bot_teams.append(bot_team)

        db.session.flush()

        # Retrieve the current team names
        user_team_name = human_team.name

        bot_team_names = [
            team.name for team in bot_teams
        ]

        # Build the format required by the Home page
        teams = build_league_teams(
            user_team_name,
            bot_team_names,
            user.username
        )

        # Synchronize league information
        league.user_team_name = user_team_name
        league.bot_team_names = bot_team_names
        league.teams_data = teams

        config = {
            "id": league.id,
            "code": league.code,
            "name": league.name,
            "creator_id": user.id,
            "creator_username": user.username,
            "bot_count": len(bot_teams),
            "user_team_name": user_team_name,
            "bot_team_names": bot_team_names,
            "team_names": [
                user_team_name,
                *bot_team_names
            ],
            "teams": teams,
            "leagues": league.football_leagues or []
        }

        user_leagues.append(config)

    db.session.commit()

    return user_leagues

@app.route('/leagues/select/<league_code>', methods=['POST'])
@auth_required()
def select_league(league_code):
    user_leagues = get_user_leagues(current_user)
    chosen = next((lg for lg in user_leagues if str(lg["code"]) == str(league_code)), None)
    if chosen:
        session["active_league_code"] = chosen["code"]
        session["league_config"] = chosen
        flash(f"Switched active league to {chosen['name']} (#{chosen['code']}).", "info")
    else:
        flash("Could not find that league under your account.", "error")
    return redirect(url_for('index'))


@app.route('/new-league', methods=['GET', 'POST'])
@auth_required()
def new_league():

    # Retrieve available football leagues
    available_leagues = get_first_division_leagues()

    league_lookup = {
        league["id"]: league
        for league in available_leagues
    }

    # Default form values
    bot_count = 7

    selected_league_ids = (
        ["39"] if "39" in league_lookup
        else [available_leagues[0]["id"]]
    )

    league_name = ""
    user_team_name = ""
    bot_team_names = list(DEFAULT_BOT_TEAM_NAMES)

    if request.method == 'POST':

        # Retrieve form information
        league_name = (
            request.form.get('league_name') or ''
        ).strip()

        user_team_name = (
            request.form.get('user_team_name') or ''
        ).strip()

        raw_bot_count = (
            request.form.get('bot_count') or ''
        ).strip()

        raw_bot_team_names = request.form.getlist(
            'bot_team_names'
        )

        submitted_leagues = request.form.getlist(
            'leagues'
        )

        dropdown_fallback = (
            request.form.get('league_dropdown') or ''
        ).strip()

        if not submitted_leagues and dropdown_fallback:
            submitted_leagues = [dropdown_fallback]

        # Remove duplicate and invalid league IDs
        valid_selected_ids = []

        for lid in submitted_leagues:

            if lid in league_lookup and lid not in valid_selected_ids:

                valid_selected_ids.append(lid)

        errors = []

        # Validate league name
        if not league_name:

            errors.append("Please enter a name for your league.")

        elif len(league_name) > 100:

            errors.append("League name cannot exceed 100 characters.")

        # Validate human team name
        if not user_team_name:

            errors.append("Please enter a name for your team.")

        elif len(user_team_name) > 100:

            errors.append("Team name cannot exceed 100 characters.")

        # Validate bot count
        try:

            bot_count_val = int(raw_bot_count)

            if not (1 <= bot_count_val <= 15):

                errors.append(
                    "Number of bots must be between 1 and 15."
                )

            else:

                bot_count = bot_count_val

        except ValueError:

            errors.append(
                "Please enter a valid number of bots."
            )

        # Retrieve and validate bot team names
        cleaned_bot_names = []

        for i in range(bot_count):

            default_name = DEFAULT_BOT_TEAM_NAMES[
                i % len(DEFAULT_BOT_TEAM_NAMES)
            ]

            bot_name = ""

            if i < len(raw_bot_team_names):

                bot_name = raw_bot_team_names[i].strip()

            if not bot_name:

                bot_name = (
                    request.form.get(
                        f"bot_team_name_{i + 1}"
                    ) or ""
                ).strip()

            cleaned_bot_names.append(
                bot_name or default_name
            )

        bot_team_names = cleaned_bot_names

        if any(len(name) > 100 for name in bot_team_names):

            errors.append(
                "Each bot team name must be 100 characters or fewer."
            )

        # Validate selected football leagues
        if not valid_selected_ids:

            errors.append(
                "Please select at least one football league."
            )

        else:

            selected_league_ids = valid_selected_ids

        # Display validation errors
        if errors:

            for err in errors:

                flash(err, 'error')

            return render_template(
                'newLeague.html',
                available_leagues=available_leagues,
                bot_count=bot_count,
                selected_league_ids=selected_league_ids,
                league_name=league_name,
                user_team_name=user_team_name,
                bot_team_names=bot_team_names,
                default_bot_team_names=DEFAULT_BOT_TEAM_NAMES
            )

        # Retrieve selected football leagues
        selected_leagues = [
            league_lookup[lid]
            for lid in valid_selected_ids
        ]

        # Retrieve existing league codes
        existing_codes = {
            str(code)
            for (code,) in db.session.query(League.code).all()
            if code
        }

        # Generate a new league code
        league_code = generate_league_code(
            existing_codes
        )

        # Build compatible team information
        teams_data = build_league_teams(
            user_team_name,
            bot_team_names,
            current_user.username
        )

        # Create the fantasy league
        created_league = League(
            code=league_code,
            name=league_name,
            number_of_bots=bot_count,
            user_team_name=user_team_name,
            bot_team_names=bot_team_names,
            teams_data=teams_data,
            football_leagues=selected_leagues,
            creator_id=current_user.id
        )

        db.session.add(created_league)

        db.session.flush()

        # Create the human team
        human_team = Team(
            name=user_team_name,
            league_id=created_league.id,
            user_id=current_user.id,
            is_bot=False
        )

        db.session.add(human_team)

        # Create bot teams
        for bot_name in bot_team_names:

            bot_team = Team(
                name=bot_name,
                league_id=created_league.id,
                user_id=None,
                is_bot=True
            )

            db.session.add(bot_team)

        # Save the league and all teams
        db.session.commit()

        # Build the active league configuration
        league_settings = {
            "id": created_league.id,
            "code": league_code,
            "name": league_name,
            "creator_id": current_user.id,
            "creator_username": current_user.username,
            "bot_count": bot_count,
            "user_team_name": user_team_name,
            "bot_team_names": bot_team_names,
            "team_names": [
                user_team_name,
                *bot_team_names
            ],
            "teams": teams_data,
            "leagues": selected_leagues
        }

        # Set the newly created league as active
        session["active_league_code"] = league_code

        session["league_config"] = league_settings

        # Prepare confirmation message
        league_names = ", ".join(
            f"{league['name']} ({league['country']})"
            for league in selected_leagues
        )

        bot_label = "bot" if bot_count == 1 else "bots"

        flash(
            f'"{league_name}" (League #{league_code}) created! '
            f'Your team "{user_team_name}" will compete against '
            f'{bot_count} {bot_label} '
            f'({bot_count + 1} total teams). '
            f'Active player pools: {league_names}.',
            'info'
        )

        return redirect(url_for('index'))

    # Display the league creation page
    return render_template(
        'newLeague.html',
        available_leagues=available_leagues,
        bot_count=bot_count,
        selected_league_ids=selected_league_ids,
        league_name=league_name,
        user_team_name=user_team_name,
        bot_team_names=bot_team_names,
        default_bot_team_names=DEFAULT_BOT_TEAM_NAMES
    )

@app.route('/api/players/search')
@auth_required()
def api_player_search():
    search_query = (request.args.get('q') or '').strip()
    if not search_query:
        return jsonify({"error": "Please enter a player name to search.", "players": []}), 400
    try:
        players = playerRequest(search_query)
        return jsonify({"query": search_query, "players": players, "count": len(players)})
    except ValueError as err:
        return jsonify({"error": str(err), "players": []}), 400
    except requests.RequestException:
        return jsonify({"error": "Unable to reach the API-Football service right now.", "players": []}), 502

@app.route('/home', methods=['GET', 'POST'])
@auth_required()
def index():
    user_leagues = get_user_leagues(current_user)
    active_code = session.get("active_league_code")
    active_league = next(
        (lg for lg in user_leagues if str(lg["code"]) == str(active_code)),
        user_leagues[0] if user_leagues else None
    )
    if active_league:
        session["active_league_code"] = active_league["code"]
        session["league_config"] = active_league

    search_query = (request.values.get('q') or request.values.get('player_name') or '').strip()
    players = []
    search_error = None

    if search_query:
        try:
            players = playerRequest(search_query)
        except ValueError as err:
            search_error = str(err)
        except requests.RequestException:
            search_error = "Unable to reach the player database right now. Please try again."

    return render_template(
        'home.html',
        players=players,
        search_query=search_query,
        search_error=search_error,
        user_leagues=user_leagues,
        user_league=active_league
    )


# ==================================================
# MY TEAM PAGE
# ==================================================

@app.route('/my-team')
@auth_required()
def my_team():

    get_user_leagues(current_user)

    # Get all teams owned by the current user
    teams = Team.query.filter_by(
        user_id=current_user.id,
        is_bot=False
    ).all()

    return render_template(
        'myTeam.html',
        teams=teams
    )

# ==================================================
# EDIT TEAM NAME
# ==================================================

@app.route('/my-team/<int:team_id>/rename', methods=['POST'])
@auth_required()
def rename_team(team_id):

    # Find the team owned by the current user
    team = Team.query.filter_by(
        id=team_id,
        user_id=current_user.id,
        is_bot=False
    ).first_or_404()

    # Get customization values
    new_name = (request.form.get('team_name') or '').strip()

    new_color = request.form.get(
        'logo_color',
        team.logo_color
    ).strip()

    # Validate team name
    if not new_name:

        flash("Please enter a team name.", "error")

    elif len(new_name) > 100:

        flash("Team name cannot exceed 100 characters.", "error")

    # Validate hexadecimal color
    elif not re.fullmatch(r"#[0-9a-fA-F]{6}", new_color):

        flash("Please select a valid logo color.", "error")

    else:

               # Update team customization
        team.name = new_name
        team.logo_color = new_color.lower()

        # Synchronize league information
        get_user_leagues(current_user)

        flash("Team customization updated successfully!", "info")

    return redirect(url_for('my_team'))


# ==================================================
# LEAGUE DASHBOARD
# ==================================================

@app.route('/league')
@auth_required()
def league_dashboard():

    get_user_leagues(current_user)

    # Get all leagues created by the current user
    leagues = League.query.filter_by(
        creator_id=current_user.id
    ).all()

    # Display the league dashboard
    return render_template(
        'league.html',
        leagues=leagues
    )

# ==================================================
# PRIVACY POLICY
# ==================================================

@app.route('/privacy')
def privacy_policy():

    return render_template('privacy.html')

@app.route('/terms')
def terms_of_service():
    return render_template('terms.html')

# API JSON cache
CACHE_FILE = "api_cache.json"

def cache_load() -> dict:
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}

def cache_save(cache_data: dict) -> None:
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache_data, f, indent=2)

def get_cached(key: str):
    cache = cache_load()
    return cache.get(key)

def set_cached(key: str, data) -> None:
    cache = cache_load()
    cache[key] = data
    cache_save(cache)

# API calling functions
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
        response = requests.get(
            f"{BASE_URL}/players/profiles",
            headers=HEADERS,
            params={"search": api_search_term},
            timeout=10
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
    if len(parts) > 1:
        first_name = parts[0].lower()
        narrowed = [
            p for p in results
            if first_name in (p.get("firstname") or "").lower()
               or first_name in (p.get("name") or "").lower()
        ]
        if narrowed:
            return narrowed

    return results

def playerRequestByID(id: str):
    clean_id = str(id).strip()
    if not clean_id or not clean_id.isdigit():
        raise ValueError("A valid numeric player ID is required.")

    target_id = int(clean_id)
    cache_key = f"id:{target_id}"

    # Check direct ID cache entry first
    cached_player = get_cached(cache_key)
    if cached_player is not None:
        return cached_player

    # Check existing player_profiles search cache to avoid unnecessary API calls
    cache = cache_load()
    for key, value in cache.items():
        if key.startswith("player_profiles:") and isinstance(value, list):
            for player in value:
                if isinstance(player, dict) and player.get("id") == target_id:
                    set_cached(cache_key, player)
                    return player

    # Query API-Football /players/profiles by player ID
    response = requests.get(
        f"{BASE_URL}/players/profiles",
        headers=HEADERS,
        params={"player": target_id},
        timeout=10
    )
    response.raise_for_status()

    entries = response.json().get("response", [])
    if not entries:
        return {}

    p = entries[0].get("player", {})
    player_info = {
        "id": p.get("id"),
        "name": p.get("name"),
        "firstname": p.get("firstname"),
        "lastname": p.get("lastname"),
        "nationality": p.get("nationality"),
        "age": p.get("age"),
        "position": p.get("position"),
        "photo": p.get("photo"),
    }
    set_cached(cache_key, player_info)
    return player_info

@app.route('/draft-room')
@auth_required()
def draftRoom():

    return render_template('draftRoom.html')

# RUN APPLICATION

if __name__ == '__main__':
    app.run(debug=True)

