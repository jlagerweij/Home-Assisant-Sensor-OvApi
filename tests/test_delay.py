"""Delay calculation of the OvApi sensor.

A bus expected before its scheduled departure has a negative delay. It used to
be reported as 1440 minutes late, because only the `.seconds` part of a
negative timedelta was read.
"""
import pytest

from .conftest import make_pass, make_sensor

TPC = "40360010"


def sensor_for(target, expected, sensor_number=0, extra_passes=None):
    passes = {"pass_under_test": make_pass(target, expected)}
    passes.update(extra_passes or {})
    return make_sensor({TPC: {"Passes": passes}}, TPC, sensor_number)


@pytest.mark.parametrize(
    "expected, delay",
    [
        ("2026-12-08T15:03:59", "0"),  # 1 s early rounds to 0, was 1440
        ("2026-12-08T15:03:45", "0"),  # 15 s early rounds to 0, was 1440
        ("2026-12-08T15:03:25", "-1"),  # 35 s early, was 1439
        ("2026-12-08T14:59:00", "-5"),  # 5 min early, was 1435
        ("2026-12-08T15:04:00", "0"),  # on time
        ("2026-12-08T15:04:05", "0"),  # 5 s late rounds down
        ("2026-12-08T15:04:59", "1"),  # 59 s late rounds up
        ("2026-12-08T15:09:00", "5"),  # 5 min late
    ],
)
def test_delay_in_minutes(expected, delay):
    sensor = sensor_for("2026-12-08T15:04:00", expected)

    assert sensor.delay == delay


def test_slightly_early_bus_shows_scheduled_departure_as_state():
    sensor = sensor_for("2026-12-08T15:04:00", "2026-12-08T15:03:59")

    assert sensor.state == "15:04"


def test_early_bus_shows_expected_departure_as_state():
    sensor = sensor_for("2026-12-08T15:04:00", "2026-12-08T14:59:00")

    assert sensor.state == "14:59"


def test_late_bus_shows_expected_departure_as_state():
    sensor = sensor_for("2026-12-08T15:04:00", "2026-12-08T15:09:00")

    assert sensor.state == "15:09"


def test_early_bus_has_minus_suffix_in_departures_list():
    later_early_bus = make_pass("2026-12-08T16:04:00", "2026-12-08T16:01:55")

    sensor = sensor_for(
        "2026-12-08T15:04:00",
        "2026-12-08T15:04:00",
        extra_passes={"later": later_early_bus},
    )

    assert sensor.departures == ["16:04 - 2m"]


def test_early_bus_has_minus_suffix_on_future_sensor():
    later_early_bus = make_pass("2026-12-08T16:04:00", "2026-12-08T16:01:55")

    sensor = sensor_for(
        "2026-12-08T15:04:00",
        "2026-12-08T15:04:00",
        sensor_number=1,
        extra_passes={"later": later_early_bus},
    )

    assert sensor.state == "16:04 -2m"
    assert sensor.delay == "-2"


def test_late_bus_has_plus_suffix_on_future_sensor():
    later_late_bus = make_pass("2026-12-08T16:04:00", "2026-12-08T16:09:00")

    sensor = sensor_for(
        "2026-12-08T15:04:00",
        "2026-12-08T15:04:00",
        sensor_number=1,
        extra_passes={"later": later_late_bus},
    )

    assert sensor.state == "16:04 +5m"
    assert sensor.delay == "5"


def test_saved_response_delays_per_journey(tpc_40360010):
    passes = tpc_40360010[TPC]["Passes"]

    delays = {}
    for sensor_number in range(len(passes)):
        sensor = make_sensor(tpc_40360010, TPC, sensor_number)
        delays[sensor.journey_number] = sensor.delay

    assert delays == {
        1623: "0",
        1035: "1",  # 59 s late
        1535: "0",  # 1 s early, was 1440
        1625: "0",
        1037: "0",  # 5 s late
        1537: "-1",  # 35 s early, was 1439
        1539: "0",
        1039: "0",  # 15 s early, was 1440
        1627: "0",
    }


def test_saved_response_departures_list(tpc_40360010):
    sensor = make_sensor(tpc_40360010, TPC)

    assert sensor.departures == [
        "15:04 + 1m",
        "15:08",
        "15:34",
        "15:34",
        "15:38 - 1m",
        "16:03",
        "16:04",
        "16:04",
    ]
