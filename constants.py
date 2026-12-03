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

ROSTER_SLOTS_TEMPLATE = [
    {"slot": "ATT 1", "pos_code": "ATT"},
    {"slot": "ATT 2", "pos_code": "ATT"},
    {"slot": "ATT 3", "pos_code": "ATT"},
    {"slot": "MID 1", "pos_code": "MID"},
    {"slot": "MID 2", "pos_code": "MID"},
    {"slot": "MID 3", "pos_code": "MID"},
    {"slot": "DEF 1", "pos_code": "DEF"},
    {"slot": "DEF 2", "pos_code": "DEF"},
    {"slot": "DEF 3", "pos_code": "DEF"},
    {"slot": "DEF 4", "pos_code": "DEF"},
    {"slot": "GK 1", "pos_code": "GK"},
]

BENCH_SLOTS_TEMPLATE = [
    {"slot": "BENCH 1", "pos_code": "BENCH"},
    {"slot": "BENCH 2", "pos_code": "BENCH"},
    {"slot": "BENCH 3", "pos_code": "BENCH"},
    {"slot": "BENCH 4", "pos_code": "BENCH"},
    {"slot": "BENCH 5", "pos_code": "BENCH"},
]

TAXI_SLOTS_TEMPLATE = [
    {"slot": "TAXI 1", "pos_code": "TAXI"},
    {"slot": "TAXI 2", "pos_code": "TAXI"},
    {"slot": "TAXI 3", "pos_code": "TAXI"},
]


POSITION_CODE_MAP = {
    "attacker": ("Attacker", "ATT"),
    "forward": ("Attacker", "ATT"),
    "striker": ("Attacker", "ATT"),
    "midfielder": ("Midfielder", "MID"),
    "defender": ("Defender", "DEF"),
    "goalkeeper": ("Goalkeeper", "GK"),
}

DEFAULT_TEAM_BUDGET_MILLIONS = 100
MIN_TEAM_BUDGET_MILLIONS = 10
MAX_TEAM_BUDGET_MILLIONS = 1000
DEFAULT_TEAM_BUDGET = DEFAULT_TEAM_BUDGET_MILLIONS * 1_000_000

MIN_PLAYER_CONTRACT_VALUE = 1_000_000
MAX_PLAYER_CONTRACT_VALUE = 100_000_000
PLAYER_CONTRACT_STEP = 100_000
CONTRACT_VALUE_RANGE_LABEL = "$1.0M – $100.0M"

# Legacy aliases retained for compatibility where fallback defaults are needed
PLACEHOLDER_PLAYER_CONTRACT_VALUE = MIN_PLAYER_CONTRACT_VALUE
PLACEHOLDER_PLAYER_CONTRACT_LABEL = "$1.0M"


# Curated fallback player pools per league ID so every chosen league has authentic players across ATT, MID, DEF, GK
CURATED_LEAGUE_PLAYERS: dict[str, list[dict]] = {
    "39": [  # Premier League (England)
        {"id": 1100, "name": "Erling Haaland", "role": "Striker • Manchester City", "position": "Attacker", "pos_code": "ATT", "age": 24, "nationality": "Norway", "proj_pts": 262.4},
        {"id": 306, "name": "Mohamed Salah", "role": "Right Winger • Liverpool", "position": "Attacker", "pos_code": "ATT", "age": 32, "nationality": "Egypt", "proj_pts": 248.5},
        {"id": 1460, "name": "Bukayo Saka", "role": "Right Winger • Arsenal", "position": "Attacker", "pos_code": "ATT", "age": 23, "nationality": "England", "proj_pts": 239.2},
        {"id": 152982, "name": "Cole Palmer", "role": "Attacking Mid • Chelsea", "position": "Midfielder", "pos_code": "MID", "age": 22, "nationality": "England", "proj_pts": 236.0},
        {"id": 44, "name": "Rodri", "role": "Central Midfield • Manchester City", "position": "Midfielder", "pos_code": "MID", "age": 28, "nationality": "Spain", "proj_pts": 226.8},
        {"id": 37127, "name": "Martin Ødegaard", "role": "Attacking Mid • Arsenal", "position": "Midfielder", "pos_code": "MID", "age": 25, "nationality": "Norway", "proj_pts": 222.5},
        {"id": 186, "name": "Son Heung-Min", "role": "Left Winger • Tottenham", "position": "Attacker", "pos_code": "ATT", "age": 32, "nationality": "South Korea", "proj_pts": 220.4},
        {"id": 284324, "name": "Alexander Isak", "role": "Striker • Newcastle", "position": "Attacker", "pos_code": "ATT", "age": 25, "nationality": "Sweden", "proj_pts": 218.0},
        {"id": 629, "name": "Kevin De Bruyne", "role": "Attacking Mid • Manchester City", "position": "Midfielder", "pos_code": "MID", "age": 33, "nationality": "Belgium", "proj_pts": 215.6},
        {"id": 2935, "name": "Declan Rice", "role": "Central Midfield • Arsenal", "position": "Midfielder", "pos_code": "MID", "age": 25, "nationality": "England", "proj_pts": 208.4},
        {"id": 1485, "name": "Bruno Fernandes", "role": "Attacking Mid • Manchester United", "position": "Midfielder", "pos_code": "MID", "age": 30, "nationality": "Portugal", "proj_pts": 206.9},
        {"id": 19366, "name": "Ollie Watkins", "role": "Striker • Aston Villa", "position": "Attacker", "pos_code": "ATT", "age": 28, "nationality": "England", "proj_pts": 212.1},
        {"id": 290, "name": "Virgil van Dijk", "role": "Centre-Back • Liverpool", "position": "Defender", "pos_code": "DEF", "age": 33, "nationality": "Netherlands", "proj_pts": 198.6},
        {"id": 22090, "name": "William Saliba", "role": "Centre-Back • Arsenal", "position": "Defender", "pos_code": "DEF", "age": 23, "nationality": "France", "proj_pts": 194.2},
        {"id": 283, "name": "Trent Alexander-Arnold", "role": "Right-Back • Liverpool", "position": "Defender", "pos_code": "DEF", "age": 26, "nationality": "England", "proj_pts": 192.8},
        {"id": 22224, "name": "Gabriel Magalhães", "role": "Centre-Back • Arsenal", "position": "Defender", "pos_code": "DEF", "age": 26, "nationality": "Brazil", "proj_pts": 189.4},
        {"id": 129033, "name": "Joško Gvardiol", "role": "Left-Back • Manchester City", "position": "Defender", "pos_code": "DEF", "age": 22, "nationality": "Croatia", "proj_pts": 186.5},
        {"id": 567, "name": "Rúben Dias", "role": "Centre-Back • Manchester City", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "Portugal", "proj_pts": 183.2},
        {"id": 18778, "name": "Pedro Porro", "role": "Right-Back • Tottenham", "position": "Defender", "pos_code": "DEF", "age": 25, "nationality": "Spain", "proj_pts": 181.0},
        {"id": 280, "name": "Alisson Becker", "role": "Goalkeeper • Liverpool", "position": "Goalkeeper", "pos_code": "GK", "age": 32, "nationality": "Brazil", "proj_pts": 182.0},
        {"id": 19465, "name": "David Raya", "role": "Goalkeeper • Arsenal", "position": "Goalkeeper", "pos_code": "GK", "age": 29, "nationality": "Spain", "proj_pts": 179.5},
        {"id": 617, "name": "Ederson", "role": "Goalkeeper • Manchester City", "position": "Goalkeeper", "pos_code": "GK", "age": 31, "nationality": "Brazil", "proj_pts": 176.2},
        {"id": 19599, "name": "Emiliano Martínez", "role": "Goalkeeper • Aston Villa", "position": "Goalkeeper", "pos_code": "GK", "age": 32, "nationality": "Argentina", "proj_pts": 174.8},
    ],
    "140": [  # La Liga (Spain)
        {"id": 278, "name": "Kylian Mbappé", "role": "Striker • Real Madrid", "position": "Attacker", "pos_code": "ATT", "age": 25, "nationality": "France", "proj_pts": 258.6},
        {"id": 762, "name": "Vinícius Júnior", "role": "Left Winger • Real Madrid", "position": "Attacker", "pos_code": "ATT", "age": 24, "nationality": "Brazil", "proj_pts": 244.0},
        {"id": 129718, "name": "Jude Bellingham", "role": "Attacking Mid • Real Madrid", "position": "Midfielder", "pos_code": "MID", "age": 21, "nationality": "England", "proj_pts": 246.2},
        {"id": 386828, "name": "Lamine Yamal", "role": "Right Winger • Barcelona", "position": "Attacker", "pos_code": "ATT", "age": 17, "nationality": "Spain", "proj_pts": 234.8},
        {"id": 521, "name": "Robert Lewandowski", "role": "Striker • Barcelona", "position": "Attacker", "pos_code": "ATT", "age": 36, "nationality": "Poland", "proj_pts": 231.5},
        {"id": 1496, "name": "Raphinha", "role": "Winger • Barcelona", "position": "Attacker", "pos_code": "ATT", "age": 27, "nationality": "Brazil", "proj_pts": 227.4},
        {"id": 56, "name": "Antoine Griezmann", "role": "Forward • Atlético Madrid", "position": "Attacker", "pos_code": "ATT", "age": 33, "nationality": "France", "proj_pts": 219.0},
        {"id": 756, "name": "Federico Valverde", "role": "Central Midfield • Real Madrid", "position": "Midfielder", "pos_code": "MID", "age": 26, "nationality": "Uruguay", "proj_pts": 223.0},
        {"id": 133609, "name": "Pedri", "role": "Central Midfield • Barcelona", "position": "Midfielder", "pos_code": "MID", "age": 22, "nationality": "Spain", "proj_pts": 214.6},
        {"id": 1323, "name": "Dani Olmo", "role": "Attacking Mid • Barcelona", "position": "Midfielder", "pos_code": "MID", "age": 26, "nationality": "Spain", "proj_pts": 210.2},
        {"id": 47315, "name": "Nico Williams", "role": "Left Winger • Athletic Club", "position": "Midfielder", "pos_code": "MID", "age": 22, "nationality": "Spain", "proj_pts": 208.0},
        {"id": 182519, "name": "Álex Baena", "role": "Attacking Mid • Villarreal", "position": "Midfielder", "pos_code": "MID", "age": 23, "nationality": "Spain", "proj_pts": 201.5},
        {"id": 2285, "name": "Antonio Rüdiger", "role": "Centre-Back • Real Madrid", "position": "Defender", "pos_code": "DEF", "age": 31, "nationality": "Germany", "proj_pts": 191.4},
        {"id": 1257, "name": "Jules Koundé", "role": "Right-Back • Barcelona", "position": "Defender", "pos_code": "DEF", "age": 26, "nationality": "France", "proj_pts": 190.1},
        {"id": 737, "name": "Dani Carvajal", "role": "Right-Back • Real Madrid", "position": "Defender", "pos_code": "DEF", "age": 32, "nationality": "Spain", "proj_pts": 187.0},
        {"id": 101814, "name": "Ronald Araújo", "role": "Centre-Back • Barcelona", "position": "Defender", "pos_code": "DEF", "age": 25, "nationality": "Uruguay", "proj_pts": 185.2},
        {"id": 396623, "name": "Pau Cubarsí", "role": "Centre-Back • Barcelona", "position": "Defender", "pos_code": "DEF", "age": 17, "nationality": "Spain", "proj_pts": 180.6},
        {"id": 47292, "name": "Robin Le Normand", "role": "Centre-Back • Atlético Madrid", "position": "Defender", "pos_code": "DEF", "age": 28, "nationality": "Spain", "proj_pts": 178.4},
        {"id": 730, "name": "Thibaut Courtois", "role": "Goalkeeper • Real Madrid", "position": "Goalkeeper", "pos_code": "GK", "age": 32, "nationality": "Belgium", "proj_pts": 183.5},
        {"id": 40, "name": "Jan Oblak", "role": "Goalkeeper • Atlético Madrid", "position": "Goalkeeper", "pos_code": "GK", "age": 31, "nationality": "Slovenia", "proj_pts": 178.9},
        {"id": 47269, "name": "Unai Simón", "role": "Goalkeeper • Athletic Club", "position": "Goalkeeper", "pos_code": "GK", "age": 27, "nationality": "Spain", "proj_pts": 175.4},
    ],
    "78": [  # Bundesliga (Germany)
        {"id": 184, "name": "Harry Kane", "role": "Striker • Bayern Munich", "position": "Attacker", "pos_code": "ATT", "age": 31, "nationality": "England", "proj_pts": 251.4},
        {"id": 203224, "name": "Florian Wirtz", "role": "Attacking Mid • Bayer Leverkusen", "position": "Midfielder", "pos_code": "MID", "age": 21, "nationality": "Germany", "proj_pts": 238.0},
        {"id": 181812, "name": "Jamal Musiala", "role": "Attacking Mid • Bayern Munich", "position": "Midfielder", "pos_code": "MID", "age": 21, "nationality": "Germany", "proj_pts": 234.2},
        {"id": 1464, "name": "Granit Xhaka", "role": "Central Midfield • Bayer Leverkusen", "position": "Midfielder", "pos_code": "MID", "age": 32, "nationality": "Switzerland", "proj_pts": 212.5},
        {"id": 24888, "name": "Loïs Openda", "role": "Striker • RB Leipzig", "position": "Attacker", "pos_code": "ATT", "age": 24, "nationality": "Belgium", "proj_pts": 221.8},
        {"id": 162189, "name": "Xavi Simons", "role": "Attacking Mid • RB Leipzig", "position": "Midfielder", "pos_code": "MID", "age": 21, "nationality": "Netherlands", "proj_pts": 219.4},
        {"id": 21393, "name": "Serhou Guirassy", "role": "Striker • Borussia Dortmund", "position": "Attacker", "pos_code": "ATT", "age": 28, "nationality": "Guinea", "proj_pts": 217.0},
        {"id": 19617, "name": "Michael Olise", "role": "Right Winger • Bayern Munich", "position": "Attacker", "pos_code": "ATT", "age": 22, "nationality": "France", "proj_pts": 215.2},
        {"id": 502, "name": "Joshua Kimmich", "role": "Midfielder • Bayern Munich", "position": "Midfielder", "pos_code": "MID", "age": 29, "nationality": "Germany", "proj_pts": 209.6},
        {"id": 984, "name": "Julian Brandt", "role": "Attacking Mid • Borussia Dortmund", "position": "Midfielder", "pos_code": "MID", "age": 28, "nationality": "Germany", "proj_pts": 201.3},
        {"id": 24809, "name": "Alejandro Grimaldo", "role": "Left Wing-Back • Bayer Leverkusen", "position": "Defender", "pos_code": "DEF", "age": 29, "nationality": "Spain", "proj_pts": 197.8},
        {"id": 152654, "name": "Jeremie Frimpong", "role": "Right Wing-Back • Bayer Leverkusen", "position": "Defender", "pos_code": "DEF", "age": 23, "nationality": "Netherlands", "proj_pts": 193.5},
        {"id": 972, "name": "Jonathan Tah", "role": "Centre-Back • Bayer Leverkusen", "position": "Defender", "pos_code": "DEF", "age": 28, "nationality": "Germany", "proj_pts": 186.0},
        {"id": 532, "name": "Alphonso Davies", "role": "Left-Back • Bayern Munich", "position": "Defender", "pos_code": "DEF", "age": 24, "nationality": "Canada", "proj_pts": 185.1},
        {"id": 1149, "name": "Dayot Upamecano", "role": "Centre-Back • Bayern Munich", "position": "Defender", "pos_code": "DEF", "age": 26, "nationality": "France", "proj_pts": 181.2},
        {"id": 25397, "name": "Nico Schlotterbeck", "role": "Centre-Back • Borussia Dortmund", "position": "Defender", "pos_code": "DEF", "age": 24, "nationality": "Germany", "proj_pts": 179.8},
        {"id": 2806, "name": "Gregor Kobel", "role": "Goalkeeper • Borussia Dortmund", "position": "Goalkeeper", "pos_code": "GK", "age": 26, "nationality": "Switzerland", "proj_pts": 180.4},
        {"id": 495, "name": "Manuel Neuer", "role": "Goalkeeper • Bayern Munich", "position": "Goalkeeper", "pos_code": "GK", "age": 38, "nationality": "Germany", "proj_pts": 176.8},
        {"id": 969, "name": "Lukáš Hrádecký", "role": "Goalkeeper • Bayer Leverkusen", "position": "Goalkeeper", "pos_code": "GK", "age": 35, "nationality": "Finland", "proj_pts": 174.0},
    ],
    "135": [  # Serie A (Italy)
        {"id": 217, "name": "Lautaro Martínez", "role": "Striker • Inter Milan", "position": "Attacker", "pos_code": "ATT", "age": 27, "nationality": "Argentina", "proj_pts": 242.6},
        {"id": 22236, "name": "Rafael Leão", "role": "Left Winger • AC Milan", "position": "Attacker", "pos_code": "ATT", "age": 25, "nationality": "Portugal", "proj_pts": 228.5},
        {"id": 48389, "name": "Khvicha Kvaratskhelia", "role": "Left Winger • Napoli", "position": "Attacker", "pos_code": "ATT", "age": 23, "nationality": "Georgia", "proj_pts": 226.0},
        {"id": 21509, "name": "Marcus Thuram", "role": "Striker • Inter Milan", "position": "Attacker", "pos_code": "ATT", "age": 27, "nationality": "France", "proj_pts": 221.4},
        {"id": 30413, "name": "Dušan Vlahović", "role": "Striker • Juventus", "position": "Attacker", "pos_code": "ATT", "age": 24, "nationality": "Serbia", "proj_pts": 216.8},
        {"id": 30558, "name": "Nicolò Barella", "role": "Central Midfield • Inter Milan", "position": "Midfielder", "pos_code": "MID", "age": 27, "nationality": "Italy", "proj_pts": 219.2},
        {"id": 1640, "name": "Hakan Çalhanoğlu", "role": "Deep Playmaker • Inter Milan", "position": "Midfielder", "pos_code": "MID", "age": 30, "nationality": "Turkey", "proj_pts": 217.5},
        {"id": 17, "name": "Christian Pulisic", "role": "Attacking Mid • AC Milan", "position": "Midfielder", "pos_code": "MID", "age": 26, "nationality": "USA", "proj_pts": 215.0},
        {"id": 47545, "name": "Teun Koopmeiners", "role": "Attacking Mid • Juventus", "position": "Midfielder", "pos_code": "MID", "age": 26, "nationality": "Netherlands", "proj_pts": 208.6},
        {"id": 30893, "name": "Federico Dimarco", "role": "Left Wing-Back • Inter Milan", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "Italy", "proj_pts": 195.4},
        {"id": 30542, "name": "Alessandro Bastoni", "role": "Centre-Back • Inter Milan", "position": "Defender", "pos_code": "DEF", "age": 25, "nationality": "Italy", "proj_pts": 191.0},
        {"id": 47300, "name": "Theo Hernández", "role": "Left-Back • AC Milan", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "France", "proj_pts": 189.8},
        {"id": 30428, "name": "Gleison Bremer", "role": "Centre-Back • Juventus", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "Brazil", "proj_pts": 185.0},
        {"id": 31010, "name": "Alessandro Buongiorno", "role": "Centre-Back • Napoli", "position": "Defender", "pos_code": "DEF", "age": 25, "nationality": "Italy", "proj_pts": 181.6},
        {"id": 22221, "name": "Mike Maignan", "role": "Goalkeeper • AC Milan", "position": "Goalkeeper", "pos_code": "GK", "age": 29, "nationality": "France", "proj_pts": 182.8},
        {"id": 2795, "name": "Yann Sommer", "role": "Goalkeeper • Inter Milan", "position": "Goalkeeper", "pos_code": "GK", "age": 35, "nationality": "Switzerland", "proj_pts": 179.2},
    ],
    "61": [  # Ligue 1 (France)
        {"id": 153, "name": "Ousmane Dembélé", "role": "Right Winger • PSG", "position": "Attacker", "pos_code": "ATT", "age": 27, "nationality": "France", "proj_pts": 231.0},
        {"id": 161904, "name": "Bradley Barcola", "role": "Left Winger • PSG", "position": "Attacker", "pos_code": "ATT", "age": 22, "nationality": "France", "proj_pts": 226.4},
        {"id": 8489, "name": "Jonathan David", "role": "Striker • Lille", "position": "Attacker", "pos_code": "ATT", "age": 24, "nationality": "Canada", "proj_pts": 220.2},
        {"id": 19187, "name": "Mason Greenwood", "role": "Forward • Marseille", "position": "Attacker", "pos_code": "ATT", "age": 23, "nationality": "England", "proj_pts": 214.0},
        {"id": 128384, "name": "Vitinha", "role": "Central Midfield • PSG", "position": "Midfielder", "pos_code": "MID", "age": 24, "nationality": "Portugal", "proj_pts": 218.5},
        {"id": 335051, "name": "Warren Zaïre-Emery", "role": "Central Midfield • PSG", "position": "Midfielder", "pos_code": "MID", "age": 18, "nationality": "France", "proj_pts": 211.0},
        {"id": 336657, "name": "João Neves", "role": "Central Midfield • PSG", "position": "Midfielder", "pos_code": "MID", "age": 20, "nationality": "Portugal", "proj_pts": 213.4},
        {"id": 156477, "name": "Rayan Cherki", "role": "Attacking Mid • Lyon", "position": "Midfielder", "pos_code": "MID", "age": 21, "nationality": "France", "proj_pts": 204.2},
        {"id": 9, "name": "Achraf Hakimi", "role": "Right-Back • PSG", "position": "Defender", "pos_code": "DEF", "age": 26, "nationality": "Morocco", "proj_pts": 196.2},
        {"id": 257, "name": "Marquinhos", "role": "Centre-Back • PSG", "position": "Defender", "pos_code": "DEF", "age": 30, "nationality": "Brazil", "proj_pts": 188.0},
        {"id": 263482, "name": "Nuno Mendes", "role": "Left-Back • PSG", "position": "Defender", "pos_code": "DEF", "age": 22, "nationality": "Portugal", "proj_pts": 185.6},
        {"id": 162479, "name": "Wilfried Singo", "role": "Centre-Back • AS Monaco", "position": "Defender", "pos_code": "DEF", "age": 23, "nationality": "Ivory Coast", "proj_pts": 179.4},
        {"id": 1622, "name": "Gianluigi Donnarumma", "role": "Goalkeeper • PSG", "position": "Goalkeeper", "pos_code": "GK", "age": 25, "nationality": "Italy", "proj_pts": 181.5},
        {"id": 162453, "name": "Lucas Chevalier", "role": "Goalkeeper • Lille", "position": "Goalkeeper", "pos_code": "GK", "age": 23, "nationality": "France", "proj_pts": 176.0},
    ],
    "71": [  # Serie A (Brazil)
        {"id": 421810, "name": "Estêvão Willian", "role": "Right Winger • Palmeiras", "position": "Attacker", "pos_code": "ATT", "age": 17, "nationality": "Brazil", "proj_pts": 233.6},
        {"id": 10174, "name": "Pedro Guilherme", "role": "Striker • Flamengo", "position": "Attacker", "pos_code": "ATT", "age": 27, "nationality": "Brazil", "proj_pts": 229.8},
        {"id": 931, "name": "Hulk", "role": "Forward • Atlético Mineiro", "position": "Attacker", "pos_code": "ATT", "age": 38, "nationality": "Brazil", "proj_pts": 221.0},
        {"id": 195103, "name": "Luiz Henrique", "role": "Right Winger • Botafogo", "position": "Attacker", "pos_code": "ATT", "age": 23, "nationality": "Brazil", "proj_pts": 218.2},
        {"id": 10321, "name": "Raphael Veiga", "role": "Attacking Mid • Palmeiras", "position": "Midfielder", "pos_code": "MID", "age": 29, "nationality": "Brazil", "proj_pts": 222.4},
        {"id": 2612, "name": "Giorgian De Arrascaeta", "role": "Attacking Mid • Flamengo", "position": "Midfielder", "pos_code": "MID", "age": 30, "nationality": "Uruguay", "proj_pts": 220.6},
        {"id": 10009, "name": "Gerson", "role": "Central Midfield • Flamengo", "position": "Midfielder", "pos_code": "MID", "age": 27, "nationality": "Brazil", "proj_pts": 211.5},
        {"id": 1972, "name": "Thiago Almada", "role": "Attacking Mid • Botafogo", "position": "Midfielder", "pos_code": "MID", "age": 23, "nationality": "Argentina", "proj_pts": 214.8},
        {"id": 9985, "name": "Gustavo Gómez", "role": "Centre-Back • Palmeiras", "position": "Defender", "pos_code": "DEF", "age": 31, "nationality": "Paraguay", "proj_pts": 189.2},
        {"id": 10162, "name": "Guilherme Arana", "role": "Left-Back • Atlético Mineiro", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "Brazil", "proj_pts": 186.4},
        {"id": 10180, "name": "Léo Ortiz", "role": "Centre-Back • Flamengo", "position": "Defender", "pos_code": "DEF", "age": 28, "nationality": "Brazil", "proj_pts": 182.0},
        {"id": 259, "name": "Thiago Silva", "role": "Centre-Back • Fluminense", "position": "Defender", "pos_code": "DEF", "age": 40, "nationality": "Brazil", "proj_pts": 179.0},
        {"id": 9974, "name": "Weverton", "role": "Goalkeeper • Palmeiras", "position": "Goalkeeper", "pos_code": "GK", "age": 36, "nationality": "Brazil", "proj_pts": 178.4},
        {"id": 5996, "name": "Agustín Rossi", "role": "Goalkeeper • Flamengo", "position": "Goalkeeper", "pos_code": "GK", "age": 29, "nationality": "Argentina", "proj_pts": 176.2},
    ],
    "242": [  # Liga Pro (Ecuador)
        {"id": 343942, "name": "Kendry Páez", "role": "Attacking Mid • Independiente del Valle", "position": "Midfielder", "pos_code": "MID", "age": 17, "nationality": "Ecuador", "proj_pts": 229.0},
        {"id": 16472, "name": "Álex Arce", "role": "Striker • LDU Quito", "position": "Attacker", "pos_code": "ATT", "age": 29, "nationality": "Paraguay", "proj_pts": 232.4},
        {"id": 16388, "name": "Jeison Medina", "role": "Striker • Independiente del Valle", "position": "Attacker", "pos_code": "ATT", "age": 29, "nationality": "Colombia", "proj_pts": 216.5},
        {"id": 16501, "name": "Janner Corozo", "role": "Winger • Barcelona SC", "position": "Attacker", "pos_code": "ATT", "age": 29, "nationality": "Ecuador", "proj_pts": 214.2},
        {"id": 16554, "name": "Dixon Arroyo", "role": "Defensive Mid • Barcelona SC", "position": "Midfielder", "pos_code": "MID", "age": 32, "nationality": "Ecuador", "proj_pts": 206.8},
        {"id": 16405, "name": "Junior Sornoza", "role": "Playmaker • Independiente del Valle", "position": "Midfielder", "pos_code": "MID", "age": 30, "nationality": "Ecuador", "proj_pts": 211.4},
        {"id": 16311, "name": "Ezequiel Piovi", "role": "Central Midfield • LDU Quito", "position": "Midfielder", "pos_code": "MID", "age": 32, "nationality": "Argentina", "proj_pts": 204.6},
        {"id": 16440, "name": "Ricardo Adé", "role": "Centre-Back • LDU Quito", "position": "Defender", "pos_code": "DEF", "age": 34, "nationality": "Haiti", "proj_pts": 187.5},
        {"id": 16419, "name": "Mateo Carabajal", "role": "Centre-Back • Independiente del Valle", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "Argentina", "proj_pts": 184.2},
        {"id": 16488, "name": "Leonel Quiñónez", "role": "Left-Back • LDU Quito", "position": "Defender", "pos_code": "DEF", "age": 31, "nationality": "Ecuador", "proj_pts": 181.0},
        {"id": 16585, "name": "Sixto Mina Arroyo", "role": "Centre-Back • Liga Pro", "position": "Defender", "pos_code": "DEF", "age": 25, "nationality": "Ecuador", "proj_pts": 177.8},
        {"id": 16301, "name": "Alexander Domínguez", "role": "Goalkeeper • LDU Quito", "position": "Goalkeeper", "pos_code": "GK", "age": 37, "nationality": "Ecuador", "proj_pts": 179.6},
        {"id": 16395, "name": "Moisés Ramírez", "role": "Goalkeeper • Independiente del Valle", "position": "Goalkeeper", "pos_code": "GK", "age": 24, "nationality": "Ecuador", "proj_pts": 175.8},
    ],
    "253": [  # Major League Soccer (USA)
        {"id": 154, "name": "Lionel Messi", "role": "Right Winger • Inter Miami", "position": "Attacker", "pos_code": "ATT", "age": 37, "nationality": "Argentina", "proj_pts": 254.0},
        {"id": 157, "name": "Luis Suárez", "role": "Striker • Inter Miami", "position": "Attacker", "pos_code": "ATT", "age": 37, "nationality": "Uruguay", "proj_pts": 229.2},
        {"id": 1903, "name": "Denis Bouanga", "role": "Left Winger • LAFC", "position": "Attacker", "pos_code": "ATT", "age": 30, "nationality": "Gabon", "proj_pts": 225.4},
        {"id": 50821, "name": "Cucho Hernández", "role": "Striker • Columbus Crew", "position": "Attacker", "pos_code": "ATT", "age": 25, "nationality": "Colombia", "proj_pts": 223.8},
        {"id": 50998, "name": "Luciano Acosta", "role": "Attacking Mid • FC Cincinnati", "position": "Midfielder", "pos_code": "MID", "age": 30, "nationality": "Argentina", "proj_pts": 224.0},
        {"id": 35532, "name": "Riqui Puig", "role": "Central Midfield • LA Galaxy", "position": "Midfielder", "pos_code": "MID", "age": 25, "nationality": "Spain", "proj_pts": 218.6},
        {"id": 136, "name": "Sergio Busquets", "role": "Defensive Mid • Inter Miami", "position": "Midfielder", "pos_code": "MID", "age": 36, "nationality": "Spain", "proj_pts": 202.0},
        {"id": 128, "name": "Jordi Alba", "role": "Left-Back • Inter Miami", "position": "Defender", "pos_code": "DEF", "age": 35, "nationality": "Spain", "proj_pts": 191.5},
        {"id": 51011, "name": "Steven Moreira", "role": "Centre-Back • Columbus Crew", "position": "Defender", "pos_code": "DEF", "age": 30, "nationality": "Cape Verde", "proj_pts": 183.4},
        {"id": 2515, "name": "Hugo Lloris", "role": "Goalkeeper • LAFC", "position": "Goalkeeper", "pos_code": "GK", "age": 37, "nationality": "France", "proj_pts": 177.2},
    ],
    "88": [  # Eredivisie (Netherlands)
        {"id": 37162, "name": "Santiago Giménez", "role": "Striker • Feyenoord", "position": "Attacker", "pos_code": "ATT", "age": 23, "nationality": "Mexico", "proj_pts": 227.0},
        {"id": 538, "name": "Luuk de Jong", "role": "Striker • PSV Eindhoven", "position": "Attacker", "pos_code": "ATT", "age": 34, "nationality": "Netherlands", "proj_pts": 224.6},
        {"id": 161897, "name": "Johan Bakayoko", "role": "Right Winger • PSV Eindhoven", "position": "Attacker", "pos_code": "ATT", "age": 21, "nationality": "Belgium", "proj_pts": 216.0},
        {"id": 36899, "name": "Joey Veerman", "role": "Deep Playmaker • PSV Eindhoven", "position": "Midfielder", "pos_code": "MID", "age": 26, "nationality": "Netherlands", "proj_pts": 215.2},
        {"id": 38750, "name": "Quinten Timber", "role": "Central Midfield • Feyenoord", "position": "Midfielder", "pos_code": "MID", "age": 23, "nationality": "Netherlands", "proj_pts": 209.4},
        {"id": 37205, "name": "Dávid Hancko", "role": "Centre-Back • Feyenoord", "position": "Defender", "pos_code": "DEF", "age": 26, "nationality": "Slovakia", "proj_pts": 188.6},
        {"id": 36895, "name": "Olivier Boscagli", "role": "Centre-Back • PSV Eindhoven", "position": "Defender", "pos_code": "DEF", "age": 27, "nationality": "France", "proj_pts": 185.2},
        {"id": 2598, "name": "Walter Benítez", "role": "Goalkeeper • PSV Eindhoven", "position": "Goalkeeper", "pos_code": "GK", "age": 31, "nationality": "Argentina", "proj_pts": 177.5},
    ],
    "94": [  # Primeira Liga (Portugal)
        {"id": 18979, "name": "Viktor Gyökeres", "role": "Striker • Sporting CP", "position": "Attacker", "pos_code": "ATT", "age": 26, "nationality": "Sweden", "proj_pts": 249.8},
        {"id": 266, "name": "Ángel Di María", "role": "Right Winger • Benfica", "position": "Attacker", "pos_code": "ATT", "age": 36, "nationality": "Argentina", "proj_pts": 218.4},
        {"id": 41115, "name": "Pedro Gonçalves", "role": "Attacking Mid • Sporting CP", "position": "Midfielder", "pos_code": "MID", "age": 26, "nationality": "Portugal", "proj_pts": 223.2},
        {"id": 127820, "name": "Morten Hjulmand", "role": "Defensive Mid • Sporting CP", "position": "Midfielder", "pos_code": "MID", "age": 25, "nationality": "Denmark", "proj_pts": 207.0},
        {"id": 162100, "name": "Gonçalo Inácio", "role": "Centre-Back • Sporting CP", "position": "Defender", "pos_code": "DEF", "age": 23, "nationality": "Portugal", "proj_pts": 189.0},
        {"id": 335012, "name": "Ousmane Diomande", "role": "Centre-Back • Sporting CP", "position": "Defender", "pos_code": "DEF", "age": 20, "nationality": "Ivory Coast", "proj_pts": 184.6},
        {"id": 161874, "name": "Diogo Costa", "role": "Goalkeeper • FC Porto", "position": "Goalkeeper", "pos_code": "GK", "age": 25, "nationality": "Portugal", "proj_pts": 181.8},
    ],
    "262": [  # Liga MX (Mexico)
        {"id": 2472, "name": "André-Pierre Gignac", "role": "Striker • Tigres UANL", "position": "Attacker", "pos_code": "ATT", "age": 38, "nationality": "France", "proj_pts": 219.5},
        {"id": 35611, "name": "Henry Martín", "role": "Striker • Club América", "position": "Attacker", "pos_code": "ATT", "age": 32, "nationality": "Mexico", "proj_pts": 223.0},
        {"id": 2514, "name": "Sergio Canales", "role": "Attacking Mid • Monterrey", "position": "Midfielder", "pos_code": "MID", "age": 33, "nationality": "Spain", "proj_pts": 218.2},
        {"id": 35601, "name": "Álvaro Fidalgo", "role": "Central Midfield • Club América", "position": "Midfielder", "pos_code": "MID", "age": 27, "nationality": "Spain", "proj_pts": 209.6},
        {"id": 35580, "name": "Jesús Gallardo", "role": "Left-Back • Toluca", "position": "Defender", "pos_code": "DEF", "age": 30, "nationality": "Mexico", "proj_pts": 184.0},
        {"id": 35608, "name": "Luis Malagón", "role": "Goalkeeper • Club América", "position": "Goalkeeper", "pos_code": "GK", "age": 27, "nationality": "Mexico", "proj_pts": 178.0},
    ],
}
