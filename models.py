# Defines database models and schema setup.
from flask_security import RoleMixin, UserMixin

from extensions import db

roles_users = db.Table(
    "roles_users",
    db.Column("user_id", db.Integer(), db.ForeignKey("user.id")),
    db.Column("role_id", db.Integer(), db.ForeignKey("role.id")),
)


# Defines role.
class Role(db.Model, RoleMixin):
    id = db.Column(db.Integer(), primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    description = db.Column(db.String(255))

    users = db.relationship(
        "User",
        secondary=roles_users,
        back_populates="roles",
    )


# Defines user.
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False)
    username = db.Column(db.String(255), unique=True, nullable=False)
    password = db.Column(db.String(255), nullable=True)
    active = db.Column(db.Boolean(), nullable=False)
    fs_uniquifier = db.Column(db.String(64), unique=True, nullable=False)

    roles = db.relationship(
        "Role",
        secondary=roles_users,
        back_populates="users",
    )

    leagues = db.relationship(
        "League",
        back_populates="creator",
    )


# Defines league.
class League(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), nullable=True)
    name = db.Column(db.String(100), nullable=False)
    number_of_bots = db.Column(db.Integer, default=0, nullable=False)
    team_budget = db.Column(db.Integer, default=100_000_000, nullable=False)
    user_team_name = db.Column(db.String(100), nullable=True)
    bot_team_names = db.Column(db.JSON, nullable=True)
    teams = db.Column(db.JSON, nullable=True)
    football_leagues = db.Column(db.JSON, nullable=False)
    draft_state = db.Column(db.JSON, nullable=True)

    creator_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
    )

    creator = db.relationship(
        "User",
        back_populates="leagues",
    )


# Handles ensure league schema.
def ensure_league_schema() -> None:
    """Ensure new columns exist on the SQLite league table for existing databases."""
    try:
        columns_info = db.session.execute(db.text("PRAGMA table_info(league)")).fetchall()
        existing_cols = {row[1] for row in columns_info}
        migrations = [
            ("code", "VARCHAR(20)"),
            ("team_budget", "INTEGER DEFAULT 100000000"),
            ("user_team_name", "VARCHAR(100)"),
            ("bot_team_names", "JSON"),
            ("teams", "JSON"),
            ("draft_state", "JSON"),
        ]
        altered = False
        for col_name, col_type in migrations:
            # This runs when the database has an existing column list and the new column has not already been added.
            if existing_cols and col_name not in existing_cols:
                db.session.execute(db.text(f"ALTER TABLE league ADD COLUMN {col_name} {col_type}"))
                altered = True
        # This runs when the database schema was updated.
        if altered:
            db.session.commit()
    except Exception:
        db.session.rollback()
