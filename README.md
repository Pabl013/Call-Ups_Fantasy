# Call-Ups Fantasy

Call-Ups Fantasy is a football fantasy-management web application built with Flask. Users create leagues, customize clubs, draft real football players, manage Starting XI, bench, and taxi-squad slots, recruit and trade players, and compare weekly fantasy totals. Bot clubs participate in the draft and use the same budgets, rosters, player contracts, and league rules as the user.

## Libraries and Requirements

- Python 3.10 or newer
- Flask
- Flask-SQLAlchemy
- Flask-Security-Too
- Flask-WTF
- SQLAlchemy
- Requests
- python-dotenv
- Bcrypt
- Jinja2
- Werkzeug
- email-validator
- SQLite for the default local database

Frontend assets use plain HTML, CSS, and JavaScript; no frontend framework is required.

### Local setup

1. Create and activate a virtual environment.
2. Install the Python dependencies:

   ```bash
   pip install Flask Flask-SQLAlchemy Flask-Security-Too Flask-WTF requests python-dotenv bcrypt email-validator
   ```

3. Copy `.env.example` to `.env`.
4. Set `SECRET_KEY`, `SECURITY_PASSWORD_SALT`, and `API_FOOTBALL_KEY` in `.env`.
5. Run the application with:

   ```bash
   python app.py
   ```

## How Bot Draft Selections Work

The draft uses a snake-style round order. The first round places up to three bot teams before the human manager, if enough bots exist.

For every bot pick, the application:

1. Finds open roster positions in the bot's squad.
2. Removes unavailable or unaffordable players.
3. Keeps enough remaining budget reserved for at least the minimum contract value of the players still needed to fill open slots.
4. Limits candidates to the bot's eligible football leagues and open positions.
5. If fewer than 24 eligible candidates are available, all eligible candidates are considered. Otherwise, the bot evaluates the top 24 candidates in the prepared player list.
6. Scores each candidate using projected fantasy points, then subtracts 3.5 points for each prior pick from the same league and a budget-cap penalty for expensive players.

A candidate that uses more than 45% of the bot's remaining budget receives a penalty based on the amount above that threshold. The bot chooses the candidate with the highest resulting score.

## How a Player's Fantasy Score Is Calculated

Player match points start from appearance: 1 point for fewer than 60 minutes and 2 points for at least 60 minutes. Additional points are summed from the match statistics returned for the player.

Common rules include:

- Assists: 3 points each
- Key passes: 2 points for every pair
- Penalties won: 2 points each
- Penalties missed or conceded: minus 2 points each
- Yellow cards: minus 1 point each
- Red cards or a second yellow: minus 3 points
- Own goals: minus 2 points each
- Match rating of 7.0 or higher: 3 points; 8.0 or higher: 5 points

Position-specific rules are:

- **Attacker:** goals score 4 points each
- **Midfielder:** goals score 5 points each
- **Defender:** goals score 6 points each
- **Goalkeeper:** goals score 10 points each

Clean sheets, shots on target, dribbles, defensive actions, passing accuracy, saves, penalty saves, and goals conceded can add or subtract further points. Clean sheets require at least 60 minutes played. Defenders receive 4 clean-sheet points and goalkeepers receive 4; midfielders receive 1; attackers receive none.

The application adds the breakdown values together to produce the player's final match score.

## How a Player Contract Value Is Calculated

A player's contract is based on a raw performance score calculated from season statistics. The score uses the player's average match rating, goals, assists, saves, goals conceded, key passes, tackles, interceptions, yellow and red cards, and minutes played. The formula gives different weights to attackers, midfielders, defenders, and goalkeepers, and increases or decreases the result according to playing time.

The application then normalizes that raw score against the minimum and maximum raw scores in the selected pool. The normalized value is squared and mapped onto the contract range:

```text
$1.0M minimum to $100.0M maximum
```

The result is rounded to $100,000 contract increments and formatted as a million-dollar value in the interface.

## APIs and External Extensions

- **API-Football / API-Sports Football API** - supplies leagues, teams, player profiles, fixtures, and match statistics
- **API-Football player media** - supplies player images
- **Google Fonts** - provides the Inter font used by the interface
- **Flask-Security-Too** - provides authentication, user and role management, password hashing, and login protection
- **Flask-SQLAlchemy** - provides the SQLAlchemy database integration
- **Flask-WTF CSRFProtect** - protects form and API requests from CSRF attacks
- **SQLite** - stores the default application and league data

API documentation: [API-Football v3 documentation](https://api-sports.io/documentation/football/v3#section/Introduction)

## Legal

- [Privacy Policy](/privacy)
- [Terms and Conditions](/terms)

## Project Owners

- Josue Lizarzaburu Arias
- Joaquim Petrucha
