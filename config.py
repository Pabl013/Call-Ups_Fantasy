# Defines application configuration settings.
import os
from dotenv import load_dotenv

load_dotenv()

# This stops startup when the secret key or security password salt is missing.
if not os.environ.get("SECRET_KEY") or not os.environ.get("SECURITY_PASSWORD_SALT"):
    raise RuntimeError(
        "Missing SECRET_KEY or SECURITY_PASSWORD_SALT environment variables. "
    )

API_KEY = os.environ.get("API_FOOTBALL_KEY")
# This stops startup when the API key is missing.
if not API_KEY:
    raise RuntimeError("API_FOOTBALL_KEY is missing. Check your .env file.")

BASE_URL = "https://v3.football.api-sports.io"
HEADERS = {
    "x-apisports-key": API_KEY
}

LEAGUES_FILE = "leagues.json"
CACHE_FILE = "api_cache.json"


# Defines environment configuration
class Config:
    SECRET_KEY = os.environ["SECRET_KEY"]

    SECURITY_USERNAME_ENABLE = True
    SECURITY_USERNAME_REQUIRED = True

    SECURITY_PASSWORD_SALT = os.environ["SECURITY_PASSWORD_SALT"]
    SECURITY_PASSWORD_HASH = "bcrypt"
    SECURITY_RECOVERABLE = False

    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///app.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Flask-Security registration & email settings
    SECURITY_REGISTERABLE = True
    SECURITY_SEND_REGISTER_EMAIL = False
    SECURITY_EMAIL_VALIDATOR_ARGS = {
        "check_deliverability": False
    }

    # Security URLs
    SECURITY_LOGIN_URL = "/login"
    SECURITY_REGISTER_URL = "/signup"
    SECURITY_LOGOUT_URL = "/logout"

    # Security templates
    SECURITY_LOGIN_USER_TEMPLATE = "login.html"
    SECURITY_REGISTER_USER_TEMPLATE = "signup.html"

    # Redirects
    SECURITY_POST_LOGIN_VIEW = "/home"
    SECURITY_POST_LOGOUT_VIEW = "/"
    SECURITY_POST_REGISTER_VIEW = "/new-league"
    SECURITY_UNAUTHORIZED_VIEW = "/"
