"""Rendering of the departure table template, ovapi.jinja.

The template is rendered with plain Jinja2, the way a Markdown card uses it.
The Home Assistant functions it calls (`states`, `now`, `as_timestamp` and
`timestamp_custom`) are replaced by small stand-ins, so these tests cover the
logic of the template, not Home Assistant's own template engine.
"""
import re
from datetime import datetime
from html import unescape
from pathlib import Path
from types import SimpleNamespace

import pytest
from jinja2 import Environment, FileSystemLoader, StrictUndefined

REPO_ROOT = Path(__file__).parent.parent
NOW = datetime(2026, 12, 8, 15, 0, 0)


def make_state(state, delay="0", **attributes):
    """Build a state object with the attributes the OvApi sensor sets."""
    attrs = {
        "provider": "NL",
        "line_name": "Bus 105 - Arnhem CS",
        "journey_number": 1035,
        "line_planning_number": "E105",
        "trip_stop_status": "DRIVING",
        "delay": delay,
    }
    attrs.update(attributes)
    return SimpleNamespace(state=state, attributes=attrs)


def render(states, call="journey_card('bus_105')"):
    """Render the card for the given {entity_id: state object} mapping."""
    env = Environment(loader=FileSystemLoader(REPO_ROOT), undefined=StrictUndefined)
    env.globals["states"] = _States(states)
    env.globals["now"] = lambda: NOW
    env.filters["as_timestamp"] = lambda value: value.timestamp()
    env.filters["timestamp_custom"] = lambda value, fmt: datetime.fromtimestamp(value).strftime(fmt)
    source = "{% from 'ovapi.jinja' import journey_card %}{{ " + call + " }}"
    return env.from_string(source).render()


class _States(dict):
    """Like Home Assistant's `states`: an unknown entity gives None, not an error."""

    def __missing__(self, key):
        return None


def rows(html):
    """Return the (line, departure) text of every data row of the table."""
    result = []
    for row in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        cells = re.findall(r"<td>(.*?)</td>", row, re.S)
        if cells:
            result.append(tuple(_text(cell) for cell in cells))
    return result


def _text(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", "", html)).split())


def departures(html):
    return [departure for _line, departure in rows(html)]


def test_header_and_line_name():
    html = render({"sensor.bus_105": make_state("15:04")})

    assert re.findall(r"<th>(.*?)</th>", html) == ["Line", "Departure"]
    assert rows(html) == [("Bus 105 - Arnhem CS", "🚌 15:04")]


@pytest.mark.parametrize(
    "state, delay, departure",
    [
        ("15:04", "0", "🚌 15:04"),  # on time: no delay shown
        ("15:09", "5", "🚌 15:09 +5m"),  # late: expected time and delay
        ("14:59", "-5", "🚌 14:59 -5m"),  # early
        ("15:05", "1", "🚌 15:05 +1m"),
    ],
)
def test_first_row_shows_delay_from_attribute(state, delay, departure):
    html = render({"sensor.bus_105": make_state(state, delay)})

    assert departures(html) == [departure]


@pytest.mark.parametrize(
    "state, delay, departure",
    [
        ("15:34", "0", "🚌 15:34"),
        ("15:34 +4m", "4", "🚌 15:34 +4m"),  # the state already holds the delay
        ("15:34 -2m", "-2", "🚌 15:34 -2m"),
    ],
)
def test_future_row_shows_delay_only_once(state, delay, departure):
    html = render(
        {
            "sensor.bus_105": make_state("15:04"),
            "sensor.bus_105_future_1": make_state(state, delay),
        }
    )

    assert departures(html) == ["🚌 15:04", departure]


def test_shows_base_sensor_and_five_future_sensors():
    states = {"sensor.bus_105": make_state("15:04")}
    for i in range(1, 8):
        states[f"sensor.bus_105_future_{i}"] = make_state(f"16:0{i}")

    html = render(states)

    assert departures(html) == [
        "🚌 15:04",
        "🚌 16:01",
        "🚌 16:02",
        "🚌 16:03",
        "🚌 16:04",
        "🚌 16:05",
    ]


def test_skips_unknown_and_missing_sensors():
    html = render(
        {
            "sensor.bus_105": make_state("15:04"),
            "sensor.bus_105_future_1": make_state("unknown", "unknown"),
            # future_2 does not exist
            "sensor.bus_105_future_3": make_state("16:04"),
        }
    )

    assert departures(html) == ["🚌 15:04", "🚌 16:04"]


def test_no_rows_when_the_sensor_does_not_exist():
    html = render({})

    assert rows(html) == []


@pytest.mark.parametrize(
    "status, departure",
    [
        ("DRIVING", "🚌 15:09 +5m"),
        ("PLANNED", "🚌 15:09 +5m"),
        ("ARRIVED", "🚌 15:09 +5m arrived"),  # any other status is shown as text
        ("PASSED", "🚌 15:09 +5m passed"),
        ("OFFROUTE", "🚌 15:09 +5m offroute"),
        ("CANCEL", "🚌 15:09 +5m ❗"),
        ("UNKNOWN", "🚌 15:09 +5m ❓"),
        ("unknown", "🚌 15:09 +5m ❓"),  # the sensor's own value when OvApi sends no status
    ],
)
def test_status_marker(status, departure):
    html = render({"sensor.bus_105": make_state("15:09", "5", trip_stop_status=status)})

    assert departures(html) == [departure]


def test_row_without_status_attribute():
    state = make_state("15:04")
    del state.attributes["trip_stop_status"]

    html = render({"sensor.bus_105": state})

    assert departures(html) == ["🚌 15:04"]


def links(html):
    return re.findall(r'<a href="([^"]*)">', html)


def test_journey_link_uses_provider_line_journey_and_date():
    html = render({"sensor.bus_105": make_state("15:04")})

    assert links(html) == ["https://drgl.nl/journey/NL:E105:1035/20261208/"]


def test_journey_link_with_provider_override():
    html = render(
        {
            "sensor.bus_105": make_state("15:04"),
            "sensor.bus_105_future_1": make_state("15:34", journey_number=1037),
        },
        call="journey_card('bus_105', 'HERMES')",
    )

    assert links(html) == [
        "https://drgl.nl/journey/HERMES:E105:1035/20261208/",
        "https://drgl.nl/journey/HERMES:E105:1037/20261208/",
    ]


def make_enroute(*journeys):
    return SimpleNamespace(state=str(len(journeys)), attributes={"journeys": list(journeys)})


def make_journey(**fields):
    journey = {
        "line_name": "Bus 108 - Apeldoorn Station",
        "journey_number": 1535,
        "line_planning_number": "E108",
        "provider": "CXX",
        "expected_arrival": "15:41",
        "arrival_delay": 0,
        "trip_stop_status": "DRIVING",
    }
    journey.update(fields)
    return journey


def test_en_route_rows_come_before_the_departures():
    html = render(
        {
            "sensor.bus_105": make_state("15:34"),
            "sensor.bus_105_enroute": make_enroute(make_journey()),
        }
    )

    assert rows(html) == [
        ("Bus 108 - Apeldoorn Station", "🚌 en route, arrives 15:41"),
        ("Bus 105 - Arnhem CS", "🚌 15:34"),
    ]


@pytest.mark.parametrize(
    "fields, text",
    [
        ({"arrival_delay": 3}, "🚌 en route, arrives 15:41 +3m"),
        ({"arrival_delay": -2}, "🚌 en route, arrives 15:41 -2m"),
        ({"arrival_delay": None}, "🚌 en route, arrives 15:41"),
        ({"expected_arrival": None, "arrival_delay": None}, "🚌 en route"),
        ({"trip_stop_status": "CANCEL"}, "🚌 en route, arrives 15:41 ❗"),
        ({"trip_stop_status": "OFFROUTE"}, "🚌 en route, arrives 15:41 offroute"),
        ({"trip_stop_status": None}, "🚌 en route, arrives 15:41"),
    ],
)
def test_en_route_row(fields, text):
    html = render({"sensor.bus_105_enroute": make_enroute(make_journey(**fields))})

    assert departures(html) == [text]


def test_en_route_link_uses_the_owner_the_journey_was_found_under():
    html = render({"sensor.bus_105_enroute": make_enroute(make_journey())})

    assert links(html) == ["https://drgl.nl/journey/CXX:E108:1535/20261208/"]


def test_no_en_route_rows_when_nothing_is_en_route():
    html = render(
        {
            "sensor.bus_105": make_state("15:34"),
            "sensor.bus_105_enroute": make_enroute(),
        }
    )

    assert departures(html) == ["🚌 15:34"]
