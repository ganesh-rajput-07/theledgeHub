"""What the app may do right now, decided from the stored licence alone (no internet needed).

Rules, first match wins:

    no licence                                   setup          nothing until the owner sets up this computer
    clock earlier than the latest time seen - 1h  clock_wrong    nothing (dates can't be trusted)
      or earlier than the licence's issue time
    after export_until                           locked         nothing; data stays on the computer
    the server refused the last check-in         refused        read and export only (blocked, expired, …)
    after access_until                           expired        read and export only
    after offline_until                          offline        read and export only, until it checks in
    after the last paid day (grace days)         grace          everything, with a red banner
    otherwise                                    active         everything
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
CLOCK_TOLERANCE = timedelta(hours=1)  # clocks drift and get corrected; anything more is a clock turned back
WORKING, EXPORT_ONLY = {"active", "grace"}, {"refused", "expired", "offline"}


@dataclass(frozen=True)
class LicenceState:
    code: str
    message: str
    firm: str | None = None
    plan: str | None = None
    ends_on: date | None = None
    days_left: int | None = None  # paid days left including today (0 or less in grace)
    access_until: datetime | None = None
    export_until: datetime | None = None
    offline_until: datetime | None = None
    trial: bool = False
    warnings: list[str] = field(default_factory=list)

    @property
    def can_work(self) -> bool:
        return self.code in WORKING

    @property
    def can_export(self) -> bool:
        return self.code in WORKING or self.code in EXPORT_ONLY


def _at(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def _day(moment: datetime) -> str:
    return f"{moment.astimezone(IST):%d %b %Y}"


def evaluate(
    claims: dict | None, *, now: datetime, latest_seen: datetime | None, refusal: dict | None = None
) -> LicenceState:
    if claims is None:
        return LicenceState(
            "setup", "KnowledgeHub isn't set up on this computer yet. The owner signs in once to set it up."
        )
    issued = _at(claims["iat"])
    if now < issued - timedelta(minutes=5) or (latest_seen and now < latest_seen - CLOCK_TOLERANCE):
        return LicenceState(
            "clock_wrong",
            "This computer's date and time look wrong. Correct them in Windows settings, or connect to the internet.",
        )
    access, export, offline = _at(claims["access_until"]), _at(claims["export_until"]), _at(claims["offline_until"])
    ends_on = date.fromisoformat(claims["ends_on"])
    common = {
        "firm": claims["firm"]["name"],
        "plan": claims["plan"]["name"],
        "ends_on": ends_on,
        "days_left": (ends_on - now.astimezone(IST).date()).days + 1,
        "access_until": access,
        "export_until": export,
        "offline_until": offline,
        "trial": bool(claims.get("trial")),
    }
    export_note = f" You can still export your data until {_day(export)}."
    if now >= export:
        return LicenceState(
            "locked", f"Your licence ended on {ends_on:%d %b %Y}. Enter a renewal key to continue.", **common
        )
    if refusal:
        return LicenceState("refused", str(refusal.get("message", "Your licence was refused.")) + export_note, **common)
    if now >= access:
        return LicenceState(
            "expired",
            f"Your subscription ended on {ends_on:%d %b %Y}. Enter a renewal key to continue." + export_note,
            **common,
        )
    if now >= offline:
        return LicenceState(
            "offline",
            "The main computer hasn't reached the licence server since "
            f"{_day(issued)}. Connect it to the internet "
            "for a moment to continue." + export_note,
            **common,
        )
    warnings = []
    if offline - now <= timedelta(hours=24):
        warnings.append(f"Connect the main computer to the internet before {offline.astimezone(IST):%d %b, %H:%M}.")
    if common["days_left"] <= 0:
        return LicenceState(
            "grace",
            f"Your subscription ended on {ends_on:%d %b %Y}. The app stops on {_day(access - timedelta(seconds=1))}: "
            "enter a renewal key to continue.",
            warnings=warnings,
            **common,
        )
    if common["days_left"] <= 7:
        warnings.append(f"Your subscription ends on {ends_on:%d %b %Y} ({common['days_left']} day(s) left).")
    return LicenceState("active", "Licence active.", warnings=warnings, **common)
