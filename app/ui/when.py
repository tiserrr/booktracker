"""The "When" choice (partials/when_field.html): today, yesterday or another date."""
from datetime import date, timedelta


class WhenError(ValueError):
    pass


def parse_when(form, today: date) -> date:
    """The chosen day. No choice at all (a page opened before this field existed) means today."""
    when = form.get("when") or "today"
    if when == "today":
        return today
    if when == "yesterday":
        return today - timedelta(days=1)
    try:
        day = date.fromisoformat((form.get("on") or "").strip())
    except ValueError:
        raise WhenError("Choose a date")
    if day > today:
        raise WhenError("The date can't be in the future")
    return day
