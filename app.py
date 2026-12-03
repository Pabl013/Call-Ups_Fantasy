from flask import Flask
from flask_security import SQLAlchemyUserDatastore

from config import Config
from extensions import csrf, db, security
from models import Role, User, ensure_league_schema
from routes import register_routes

user_datastore = SQLAlchemyUserDatastore(db, User, Role)


# Creates app
def create_app() -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    security.init_app(app, user_datastore)
    csrf.init_app(app)

    with app.app_context():
        db.create_all()
        ensure_league_schema()

    register_routes(app)
    return app


app = create_app()


# This runs only when the application is launched directly rather than imported.
if __name__ == "__main__":
    app.run(debug=True)
