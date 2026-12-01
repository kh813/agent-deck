try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        raise ImportError(
            "tomllib (Python 3.11+) or tomli package required. Run: pip install tomli"
        )
from pathlib import Path

_root = Path(__file__).resolve().parents[2]
_config_path = _root / "config.toml"

if not _config_path.exists():
    raise FileNotFoundError(
        f"config.toml not found at {_config_path}.\n"
        "Copy config/config.toml.template to config.toml and fill in your values."
    )

with open(_config_path, "rb") as _f:
    _cfg = tomllib.load(_f)

OAUTH_CLIENT_ID       = _cfg["oauth"]["client_id"]
OAUTH_CLIENT_SECRET   = _cfg["oauth"]["client_secret"]
OAUTH_PROJECT_ID      = _cfg["oauth"].get("project_id", "").strip()
# catalog_folder_id / catalog_url were previously named library_folder_id / library_url
_drive = _cfg["drive"]
CATALOG_FOLDER_ID = (_drive.get("catalog_folder_id") or _drive.get("library_folder_id", "")).strip()
CATALOG_URL       = (_drive.get("catalog_url")       or _drive.get("library_url", "")).strip()
CATALOG_FILE_ID   = (_drive.get("catalog_file_id")   or _drive.get("library_catalog_file_id", "")).strip()
# Drive file ID for backup_config.py's config/secret backup ZIP. Empty by
# default so a standalone install without this key configured just gets a
# clear error if the script is ever run, rather than crashing on KeyError.
CONFIG_BACKUP_FILE_ID = _drive.get("config_backup_file_id", "").strip()
# Drive file IDs for package_release.py's config-bundled internal
# distribution ZIP (rebuilds the public GitHub release with this org's own
# config.toml merged in). Empty by default for the same reason as above.
ORG_RELEASE_TEST_FILE_ID = _drive.get("org_release_test_file_id", "").strip()
ORG_RELEASE_PROD_FILE_ID = _drive.get("org_release_prod_file_id", "").strip()
# [company] is not declared in agent-deck's own config.toml.template — it's an
# optional overlay a wrapping project (e.g. agent-deck) supplies in its own
# config.toml. Defaults to empty so standalone agent-deck installs don't crash.
_company = _cfg.get("company", {})
COMPANY_DOMAIN        = _company.get("domain", "").strip()
PORTAL_URL            = _company.get("portal_url", "").strip()
# Any other [company] key is for org-distributed skills to read themselves.
COMPANY               = dict(_company)
USER_EMAIL            = _cfg.get("user", {}).get("email", "").strip()
CHAT_WEBHOOK_URL      = _cfg.get("notifications", {}).get("chat_webhook_url", "").strip()
GWS_ENABLED           = bool(_cfg.get("gws", {}).get("enabled", False))
CONFIG_PATH           = _config_path
