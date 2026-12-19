from dataclasses import dataclass
from os import environ


@dataclass(frozen=True)
class Settings:
    database_url: str

    @classmethod
    def from_env(cls) -> "Settings":
        database_url = environ.get("CARDINAL_DATABASE_URL", "").strip()
        if not database_url:
            raise ValueError("Set CARDINAL_DATABASE_URL to a PostgreSQL connection string.")
        return cls(database_url)
