"""Which API requests the installed app's licence allows.

    always            sign-in, sign-out, token refresh, who am I, licence status / set-up / check-in / renewal key
    active, grace     everything
    export-only       reading only (GET): documents, review data, exports, downloads; no uploads, edits or AI
      (refused, expired, offline)
    anything else     nothing (setup, clock_wrong, locked)

Refused requests get `402` with `X-Licence-Code`, and the app shows its licence screen.
"""

from app.licensing.state import LicenceState

ALWAYS = {
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
    "/api/v1/auth/refresh",
    "/api/v1/auth/me",
    "/api/v1/licence/status",
    "/api/v1/licence/activate",
    "/api/v1/licence/checkin",
    "/api/v1/licence/redeem",
}
READING = {"GET", "HEAD"}


def allowed(method: str, path: str, state: LicenceState) -> bool:
    if not path.startswith("/api/") or path in ALWAYS or state.can_work:
        return True
    return state.can_export and method in READING


def refusal_message(state: LicenceState) -> str:
    if state.can_export:
        return state.message + " Until then you can view and export your data, but not change anything."
    return state.message
