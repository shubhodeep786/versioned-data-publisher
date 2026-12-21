"""Apply sql/migrations with Flyway in Docker: `python -m versioned_publisher.migrate [migrate|info|validate]`."""

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).parents[2]
IMAGE = "flyway/flyway:11"
VARIABLE = "DATABASE_URL"


def migrate(url: str, schema: str = "public", command: str = "migrate") -> str:
    """Applied migrations are skipped, so this is safe to run every time."""
    parts = urlsplit(url)
    environment = {
        **os.environ,
        "FLYWAY_URL": f"jdbc:postgresql://{parts.hostname}:{parts.port or 5432}{parts.path}",
        "FLYWAY_USER": unquote(parts.username or "postgres"),
        "FLYWAY_PASSWORD": unquote(parts.password or ""),  # passed by name, so it is not in the process list
    }
    run = ["docker", "run", "--rm", "--network", "host", "-v", f"{ROOT / 'sql' / 'migrations'}:/flyway/sql:ro"]
    for name in ("FLYWAY_URL", "FLYWAY_USER", "FLYWAY_PASSWORD"):
        run += ["-e", name]
    # A database built before Flyway is marked as version 0, then V1 runs against it.
    run += [IMAGE, f"-schemas={schema}", "-baselineOnMigrate=true", "-baselineVersion=0", command]
    done = subprocess.run(run, check=False, env=environment, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"flyway {command} failed:\n{done.stdout}{done.stderr}")
    return done.stdout


def _url() -> str:
    value = os.environ.get(VARIABLE, "")
    env_file = ROOT / ".env"
    if not value and env_file.is_file():
        for line in env_file.read_text().splitlines():
            key, _, found = line.partition("=")
            if key.strip() == VARIABLE:
                value = found.strip()
    if not value:
        raise SystemExit(f"{VARIABLE} is not set")
    return value


if __name__ == "__main__":
    print(migrate(_url(), command=sys.argv[1] if sys.argv[1:] else "migrate"), end="")
