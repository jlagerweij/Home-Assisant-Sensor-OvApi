"""Shared helpers for the OvApi sensor tests."""
import json
from pathlib import Path

import pytest

from custom_components.ovapi.sensor import (
    CONF_LINE_FILTER,
    CONF_ROUTE_CODE,
    CONF_STOP_CODE,
    OvApiSensor,
)

FIXTURES = Path(__file__).parent / "fixtures"


class FakeOvApiData:
    """Stands in for OvApiData: serves a canned response instead of calling v0.ovapi.nl."""

    def __init__(self, payload):
        self.result = json.dumps(payload)

    def update(self):
        pass


def make_pass(target, expected, **overrides):
    """Build one entry of a 'Passes' dict with the fields the sensor reads."""
    stop = {
        "DataOwnerCode": "NL",
        "DestinationName50": "Arnhem CS",
        "ExpectedDepartureTime": expected,
        "JourneyNumber": 1035,
        "JourneyStopType": "INTERMEDIATE",
        "LinePlanningNumber": "E105",
        "LinePublicNumber": "105",
        "TargetDepartureTime": target,
        "TimingPointName": "Otterlo, Rotonde",
        "TransportType": "BUS",
        "TripStopStatus": "DRIVING",
    }
    stop.update(overrides)
    return stop


def make_sensor(payload, timing_point_code, sensor_number=0):
    """Create a timing-point sensor over a canned response and run one update."""
    sensor = OvApiSensor(
        FakeOvApiData(payload),
        "test",
        CONF_STOP_CODE,
        timing_point_code,
        CONF_ROUTE_CODE,
        CONF_LINE_FILTER,
        sensor_number,
    )
    sensor.update()
    return sensor


@pytest.fixture
def tpc_40360010():
    """Response of /tpc/40360010 saved on 2026-12-08, with early, late and on-time buses."""
    return json.loads((FIXTURES / "tpc_40360010_20261208.json").read_text())


@pytest.fixture
def tpc_40360010_before_departure():
    """Response of /tpc/40360010 saved on 2026-12-09 at 19:49, with journey 1557 of line 108 still to come."""
    return json.loads((FIXTURES / "tpc_40360010_20261209.json").read_text())


@pytest.fixture
def journey_1557():
    """Response of /journey/CXX_20261209_E108_1557_0, saved together with `tpc_40360010_before_departure`.

    The stop lists this journey as NL_20261209_E108_1557_0. Saved before the bus
    set off: all 22 stops are there and none has been passed yet.
    """
    return json.loads((FIXTURES / "journey_CXX_20261209_E108_1557_0.json").read_text())
