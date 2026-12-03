from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Preferences(Input):
    timezone: str = "Asia/Shanghai"
    weekdays: list[int] = [0, 1, 2, 3, 4]
    windows: list[tuple[str, str]] = [("08:30", "11:30"), ("14:00", "17:00")]
    repeat_minutes: int | None = Field(None, ge=1, le=1440)
    repeat_limit: int = Field(0, ge=0, le=10)

    @model_validator(mode="after")
    def valid(self):
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("unknown timezone")
        if not self.weekdays or not set(self.weekdays) <= set(range(7)):
            raise ValueError("工作日应在 0–6")
        if not self.windows or len(self.windows) > 12:
            raise ValueError("需指定工作时段")
        parsed = sorted(
            (time.fromisoformat(a), time.fromisoformat(b)) for a, b in self.windows
        )
        if any(
            a.tzinfo or b.tzinfo or a >= b or (i and parsed[i - 1][1] > a)
            for i, (a, b) in enumerate(parsed)
        ):
            raise ValueError("工作时段无效或重叠")
        return self


def free(start, end, busy, prefs, extra=()):
    tz = ZoneInfo(prefs.timezone)
    day = start.astimezone(tz).date()
    last = end.astimezone(tz).date()
    windows = list(extra)
    while day <= last:
        if day.weekday() in prefs.weekdays:
            windows.extend(
                (
                    datetime.combine(day, time.fromisoformat(a), tz),
                    datetime.combine(day, time.fromisoformat(b), tz),
                )
                for a, b in prefs.windows
            )
        day += timedelta(days=1)
    cursor = start
    for a, b in sorted(windows):
        a, b = max(a, cursor), min(b, end)
        for x, y in sorted(busy):
            if x >= b:
                break
            if y <= a:
                continue
            if a < x:
                yield a, x
            a = max(a, y)
        if a < b:
            yield a, b
        cursor = max(cursor, b)


def allocate(start, end, minutes, busy, prefs, extra=()):
    result = []
    left = minutes
    for a, b in free(start, end, busy, prefs, extra):
        n = min(left, int((b - a).total_seconds() // 60))
        if n > 0:
            result.append((a, a + timedelta(minutes=n)))
            left -= n
        if not left:
            break
    return result, left
