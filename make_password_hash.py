"""Run:  python make_password_hash.py   -> prints a hash to paste into .streamlit/secrets.toml"""
import getpass
from core.auth import hash_password

pw = getpass.getpass("New admin password: ")
if pw != getpass.getpass("Repeat: "):
    raise SystemExit("Passwords do not match.")
if len(pw) < 10:
    raise SystemExit("Use at least 10 characters.")
print("\nPaste this under [auth.users] in secrets.toml, e.g.\n")
print(f'admin = "{hash_password(pw)}"')
