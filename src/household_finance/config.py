"""Private installation settings, independent of the selected database engine."""

from __future__ import annotations

import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.engine import URL, make_url


class ConfigurationError(ValueError):
    """A neutral error: never include the rejected path, URL or secret."""


def _private_path(value: str | Path, code_roots: tuple[Path, ...]) -> Path:
    path = Path(value)
    if not path.is_absolute():
        raise ConfigurationError("CONFIG_PATH_MUST_BE_ABSOLUTE")
    path = path.resolve()
    if any(path.is_relative_to(root) or root.is_relative_to(path) for root in code_roots):
        raise ConfigurationError("CONFIG_PATH_OVERLAPS_CODE")
    return path


def _check_private_file(path: Path) -> None:
    info = path.stat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or info.st_uid != os.geteuid()
        or stat.S_IMODE(info.st_mode) & 0o077
    ):
        raise ConfigurationError("CONFIG_FILE_MUST_BE_PRIVATE")


@dataclass(frozen=True)
class Settings:
    """Construct using from_env; repr deliberately excludes private settings."""

    data_dir: Path = field(repr=False)
    database_url: URL = field(repr=False)
    code_roots: tuple[Path, ...] = field(repr=False)

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        code_root: Path | None = None,
    ) -> Settings:
        env = os.environ if environ is None else environ
        try:
            # Always protect the actual code location. For a wheel deployment,
            # CODE_DIR additionally identifies a separate source checkout.
            roots = [Path(__file__).resolve().parents[2]]
            additional_root = code_root or env.get("HOUSEHOLD_FINANCE_CODE_DIR")
            if additional_root is not None:
                extra = Path(additional_root)
                if not extra.is_absolute():
                    raise ConfigurationError("CONFIG_CODE_DIR_MUST_BE_ABSOLUTE")
                roots.append(extra.resolve())
            for candidate in (Path.cwd(), *Path.cwd().parents):
                if (candidate / "pyproject.toml").is_file() and (
                    candidate / "src" / "household_finance"
                ).is_dir():
                    roots.append(candidate.resolve())
                    break
            code_roots = tuple(dict.fromkeys(roots))
            data_dir = _private_path(
                env.get("HOUSEHOLD_FINANCE_DATA_DIR", "/var/lib/household-finance"), code_roots
            )
            raw_url = env.get("HOUSEHOLD_FINANCE_DATABASE_URL")
            secret_path = env.get("HOUSEHOLD_FINANCE_DATABASE_URL_FILE")
            if raw_url is not None and secret_path is not None:
                raise ConfigurationError("CONFIG_DATABASE_URL_AMBIGUOUS")
            if secret_path is not None:
                url_file = _private_path(secret_path, code_roots)
                _check_private_file(url_file)
                if url_file.stat().st_size > 16384:
                    raise ConfigurationError("CONFIG_DATABASE_URL_INVALID")
                raw_url = url_file.read_text(encoding="utf-8").strip()
            if raw_url is None:
                url = URL.create(
                    "sqlite+pysqlite", database=str(data_dir / "finance.sqlite3")
                )
            else:
                if not raw_url or len(raw_url) > 16384:
                    raise ConfigurationError("CONFIG_DATABASE_URL_INVALID")
                url = make_url(raw_url)

            if url.drivername in {"sqlite", "sqlite+pysqlite"}:
                if url.host or url.username or url.password or url.port or url.query:
                    raise ConfigurationError("CONFIG_SQLITE_URL_INVALID")
                if not url.database or url.database == ":memory:":
                    raise ConfigurationError("CONFIG_SQLITE_FILE_REQUIRED")
                db_path = _private_path(url.database, code_roots)
                if db_path == data_dir or not db_path.is_relative_to(data_dir):
                    raise ConfigurationError("CONFIG_SQLITE_MUST_USE_DATA_DIR")
                url = URL.create("sqlite+pysqlite", database=str(db_path))
            elif url.drivername in {"postgresql", "postgresql+psycopg"}:
                if not url.database or not url.username:
                    raise ConfigurationError("CONFIG_POSTGRES_DATABASE_AND_USER_REQUIRED")
                url = url.set(drivername="postgresql+psycopg")
            else:
                raise ConfigurationError("CONFIG_DATABASE_BACKEND_UNSUPPORTED")
            return cls(data_dir=data_dir, database_url=url, code_roots=code_roots)
        except ConfigurationError:
            raise
        except (OSError, ValueError, TypeError, UnicodeError):
            raise ConfigurationError("CONFIG_INVALID") from None
        except Exception:
            # SQLAlchemy's URL parser can raise errors containing the input.
            raise ConfigurationError("CONFIG_DATABASE_URL_INVALID") from None

    @property
    def backend(self) -> str:
        return self.database_url.get_backend_name()

    def prepare_runtime(self) -> None:
        """Create only private local storage, never a database server or role."""
        try:
            data_dir = _private_path(self.data_dir, self.code_roots)
            data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            info = data_dir.stat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077
            ):
                raise ConfigurationError("CONFIG_DATA_DIR_MUST_BE_PRIVATE")
            if self.backend == "sqlite":
                db_path = _private_path(self.database_url.database or "", self.code_roots)
                if db_path == data_dir or not db_path.is_relative_to(data_dir):
                    raise ConfigurationError("CONFIG_SQLITE_MUST_USE_DATA_DIR")
                db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                try:
                    fd = os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                except FileExistsError:
                    pass
                else:
                    os.close(fd)
                _check_private_file(db_path)
        except ConfigurationError:
            raise
        except (OSError, ValueError, TypeError):
            raise ConfigurationError("CONFIG_RUNTIME_UNAVAILABLE") from None
