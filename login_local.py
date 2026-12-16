"""Log in to Garmin once from your own computer and print the token string.

Run:  python login_local.py
Your email/password/MFA code go only to Garmin. The tokens are written to
garmin_tokens.json next to this script (git-ignored) and printed so you can
paste them into Render's GARMINTOKENS environment variable.
"""

import getpass
import pathlib

from garminconnect import Garmin


def main() -> None:
    email = input("Garmin email: ").strip()
    password = getpass.getpass("Garmin password (hidden): ")
    g = Garmin(email, password, prompt_mfa=lambda: input("MFA code: ").strip())
    g.login()
    tokens = g.client.dumps()
    out = pathlib.Path(__file__).with_name("garmin_tokens.json")
    out.write_text(tokens, encoding="utf-8")
    print(f"\nLogged in as {g.get_full_name()}.")
    print(f"Tokens saved to {out}")
    print("Keep this file private: it works like your Garmin password.")


if __name__ == "__main__":
    main()
