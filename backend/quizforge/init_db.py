from quizforge.config import Settings, load_settings
from quizforge.persistence import models  # Registers the five tables in Base.metadata.
from quizforge.persistence.database import Base, engine, verify_database


def create_data_directories(settings: Settings) -> None:
    for directory in (settings.uploads_dir, settings.backups_dir, settings.logs_dir):
        directory.mkdir(parents=True, exist_ok=True)


def main() -> None:
    create_data_directories(load_settings())
    Base.metadata.create_all(engine)
    verify_database(engine)


if __name__ == "__main__":
    main()
