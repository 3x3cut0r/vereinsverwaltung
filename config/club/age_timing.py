from datetime import date

from config.club.models import AgeTiming


def current_timing() -> str:
    settings = AgeTiming.objects.filter(pk=1).first()
    return settings.timing if settings else AgeTiming.Timing.NEXT_YEAR


def effective_date(birth: date, age: int, timing: str) -> date | None:
    if age not in (18, 65) or timing not in AgeTiming.Timing.values:
        raise ValueError("Unsupported age or timing")
    if (birth.month, birth.day) == (2, 29):
        return None
    year = birth.year + age
    if timing == AgeTiming.Timing.BIRTHDAY:
        return birth.replace(year=year) if year <= date.max.year else None
    return date(year + 1, 1, 1) if year < date.max.year else None
