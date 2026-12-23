"""agent-deck CLI mode (see app.py). Standard library only."""

# Shown by the menu's "About agent-deck". Bumped with package.json on every
# release (test_cli_mode.py fails if they differ). Kept here rather than read
# from the app or its update marker: this is the code actually running, on
# every OS, and an org install's marker only holds a date.
__version__ = "0.3.10"
