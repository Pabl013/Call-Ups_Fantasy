# Creates shared Flask extensions.
from flask_security import Security
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
security = Security()
csrf = CSRFProtect()
