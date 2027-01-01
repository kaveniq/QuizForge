from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine

from quizforge.config import Settings, load_settings
from quizforge.persistence.database import engine, verify_database


def create_data_directories(settings: Settings) -> None:
    for directory in (settings.uploads_dir, settings.backups_dir, settings.logs_dir):
        directory.mkdir(parents=True, exist_ok=True)


def upgrade_database(database_engine: Engine) -> None:
    config = Config()
    config.set_main_option(
        "script_location",
        str(Path(__file__).with_name("persistence") / "migrations").replace("%", "%%"),
    )
    with database_engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def main() -> None:
    create_data_directories(load_settings())
    upgrade_database(engine)
    verify_database(engine)


if __name__ == "__main__":
    main()
