"""The monthly report. See README.md."""

NAME_WIDTH, AMOUNT_WIDTH = 28, 12


def format_amount(cents):
    sign = "-" if cents < 0 else ""
    units, rest = divmod(abs(cents), 100)
    return f"{sign}{units:,}.{rest:02d}"


def format_line(name, cents):
    return f"{name:<{NAME_WIDTH}}{format_amount(cents):>{AMOUNT_WIDTH}}"


def render_report(title, rows):
    raise NotImplementedError
