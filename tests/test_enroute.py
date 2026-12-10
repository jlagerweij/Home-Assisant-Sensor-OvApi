"""Following a vehicle after it has left the stop.

OvApi removes a vehicle from the stop once it has departed. The tracker notices
that, looks the journey up on /journey/<id> and reports it as en route until it
reaches the destination.
"""
import json
from datetime import datetime

import pytest

from custom_components.ovapi.enroute import EnrouteTracker, JourneyFetchError, journey_progress
from custom_components.ovapi.sensor import (
    CONF_LINE_FILTER,
    CONF_ROUTE_CODE,
    CONF_STOP_CODE,
    OvApiEnrouteSensor,
)

from .conftest import FakeOvApiData, make_pass

TPC = "40360010"
STOP_KEY = "NL_20261208_E108_1535_0"
JOURNEY_ID = "CXX_20261208_E108_1535_0"
DEPARTURE = "2026-12-08T15:08:00"


def at(time):
    return datetime.fromisoformat("2026-12-08T" + time)


def bus_at_stop(**overrides):
    """The pass of journey 1535 at Otterlo, Rotonde, the 8th stop of line 108."""
    fields = {
        "DestinationName50": "Apeldoorn Station",
        "FortifyOrderNumber": 0,
        "JourneyNumber": 1535,
        "LinePlanningNumber": "E108",
        "LinePublicNumber": "108",
        "OperationDate": "2026-12-08",
        "TimingPointCode": TPC,
        "UserStopOrderNumber": 8,
    }
    fields.update(overrides)
    return make_pass(DEPARTURE, DEPARTURE, **fields)


def journey_stop(order, name, status, target, expected=None, **overrides):
    stop = {
        "ExpectedArrivalTime": "2026-12-08T" + (expected or target),
        "FortifyOrderNumber": 0,
        "JourneyNumber": 1535,
        "JourneyStopType": "INTERMEDIATE",
        "LinePlanningNumber": "E108",
        "OperationDate": "2026-12-08",
        "TargetArrivalTime": "2026-12-08T" + target,
        "TimingPointCode": str(40550000 + order),
        "TimingPointName": name,
        "TripStopStatus": status,
        "UserStopOrderNumber": order,
    }
    stop.update(overrides)
    return stop


def journey(*stops, journey_id=JOURNEY_ID):
    return {journey_id: {"ServerTime": "2026-12-08T14:10:00Z", "Stops": {str(s["UserStopOrderNumber"]): s for s in stops}}}


def underway(hoenderloo="DRIVING", amaliapark="PLANNED", hoofdstraat="PLANNED", **last_stop):
    """Journey 1535 after Otterlo: three stops to go, running 3 minutes late."""
    return journey(
        journey_stop(8, "Otterlo, Rotonde", "PASSED", "15:08:00", TimingPointCode=TPC),
        journey_stop(15, "Hoenderloo, Centrum", hoenderloo, "15:20:00", "15:22:00"),
        journey_stop(21, "Apeldoorn, Amaliapark", amaliapark, "15:32:00", "15:35:00"),
        journey_stop(22, "Apeldoorn, Hoofdstraat", hoofdstraat, "15:38:00", "15:41:29",
                     JourneyStopType="LAST", **last_stop),
    )


class FakeOvApi:
    """Serves journeys by id and records which ids were asked for."""

    def __init__(self, journeys=None):
        self.journeys = journeys or {}
        self.requested = []
        self.failing = False

    def fetch(self, journey_id):
        self.requested.append(journey_id)
        if self.failing:
            raise JourneyFetchError("timed out")
        return self.journeys.get(journey_id)


class Clock:
    def __init__(self, time):
        self.time = at(time)

    def __call__(self):
        return self.time


def make_tracker(ovapi, clock, **kwargs):
    return EnrouteTracker(ovapi.fetch, clock, **kwargs)


def depart(tracker, clock, key=STOP_KEY, **overrides):
    """Show the bus at the stop, then let it disappear one minute later."""
    tracker.update({key: bus_at_stop(**overrides)})
    clock.time = at("15:09:00")
    tracker.update({})


@pytest.fixture
def clock():
    return Clock("15:08:00")


@pytest.fixture
def ovapi():
    return FakeOvApi({JOURNEY_ID: underway()})


# --- noticing the departure -------------------------------------------------


def test_nothing_en_route_while_the_bus_is_still_at_the_stop(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    tracker.update({STOP_KEY: bus_at_stop()})

    assert tracker.journeys == []
    assert ovapi.requested == []


def test_bus_that_disappears_from_the_stop_is_en_route(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock)

    assert tracker.journeys == [
        {
            "line_name": "Bus 108 - Apeldoorn Station",
            "destination": "Apeldoorn Station",
            "transport_type": "Bus",
            "journey_number": 1535,
            "line_planning_number": "E108",
            "provider": "CXX",
            "journey_id": JOURNEY_ID,
            "departed": "15:08",
            "arrival_stop": "Apeldoorn, Hoofdstraat",
            "expected_arrival": "15:41",
            "arrival_delay": 3,
            "next_stop": "Hoenderloo, Centrum",
            "stops_remaining": 3,
            "trip_stop_status": "DRIVING",
        }
    ]


def test_bus_still_listed_as_passed_is_en_route(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    tracker.update({STOP_KEY: bus_at_stop(TripStopStatus="PASSED")})

    assert [j["journey_number"] for j in tracker.journeys] == [1535]


def test_bus_removed_long_before_its_departure_is_not_en_route(ovapi, clock):
    clock.time = at("14:30:00")
    tracker = make_tracker(ovapi, clock)

    tracker.update({STOP_KEY: bus_at_stop()})
    tracker.update({})

    assert tracker.journeys == []


def test_cancelled_bus_is_not_en_route(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock, TripStopStatus="CANCEL")

    assert tracker.journeys == []


def test_bus_ending_at_this_stop_is_not_en_route(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock, JourneyStopType="LAST")

    assert tracker.journeys == []


def test_key_changing_owner_is_the_same_bus(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    tracker.update({STOP_KEY: bus_at_stop()})
    tracker.update({JOURNEY_ID: bus_at_stop()})

    assert tracker.journeys == []


def test_bus_back_at_the_stop_is_no_longer_en_route(ovapi, clock):
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)

    tracker.update({STOP_KEY: bus_at_stop()})

    assert tracker.journeys == []


def test_unreadable_stop_does_not_count_as_departure(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    tracker.update({STOP_KEY: bus_at_stop()})
    tracker.update(None)

    assert tracker.journeys == []


# --- finding the journey id -------------------------------------------------


def test_journey_is_found_under_another_owner_than_the_stop_uses(ovapi, clock):
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock)

    assert ovapi.requested == [STOP_KEY, JOURNEY_ID]


def test_owner_is_remembered_for_the_line(ovapi, clock):
    ovapi.journeys["CXX_20261208_E108_1537_0"] = journey(
        journey_stop(22, "Apeldoorn, Hoofdstraat", "PLANNED", "16:08:00", JourneyNumber=1537, JourneyStopType="LAST"),
        journey_id="CXX_20261208_E108_1537_0")
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)
    del ovapi.requested[:]

    tracker.update({"NL_20261208_E108_1537_0": bus_at_stop(JourneyNumber=1537)})
    tracker.update({})

    # Not tried under NL first, as the first journey of the line was.
    assert [requested for requested in ovapi.requested if "1537" in requested] == ["CXX_20261208_E108_1537_0"]


def test_key_of_the_stop_is_used_when_it_answers(clock):
    ovapi = FakeOvApi({STOP_KEY: underway()})
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock)

    assert ovapi.requested == [STOP_KEY]
    assert tracker.journeys[0]["provider"] == "NL"


def test_configured_owner_is_tried_first(clock):
    ovapi = FakeOvApi({"HERMES_20261208_E108_1535_0": underway()})
    tracker = make_tracker(ovapi, clock, data_owner="HERMES")

    depart(tracker, clock)

    assert ovapi.requested == ["HERMES_20261208_E108_1535_0"]
    assert tracker.journeys[0]["provider"] == "HERMES"


def test_response_of_another_journey_is_not_accepted(clock):
    other = journey(journey_stop(22, "Apeldoorn, Hoofdstraat", "PLANNED", "15:38:00", JourneyNumber=9999))
    ovapi = FakeOvApi({STOP_KEY: other, JOURNEY_ID: underway()})
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock)

    assert tracker.journeys[0]["journey_id"] == JOURNEY_ID


def test_bus_is_not_followed_when_no_owner_answers(clock, caplog):
    ovapi = FakeOvApi()
    tracker = make_tracker(ovapi, clock)

    depart(tracker, clock)

    assert tracker.journeys == []
    assert "journey_data_owner" in caplog.text


def test_unknown_line_is_not_looked_up_again_for_half_an_hour(clock):
    ovapi = FakeOvApi()
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)
    del ovapi.requested[:]

    tracker.update({"NL_20261208_E108_1537_0": bus_at_stop(JourneyNumber=1537)})
    tracker.update({})

    assert ovapi.requested == []


def test_journey_is_looked_up_again_when_its_id_stops_answering(ovapi, clock):
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)
    ovapi.journeys = {"ARR_20261208_E108_1535_0": underway()}

    tracker.update({})

    assert tracker.journeys[0]["journey_id"] == "ARR_20261208_E108_1535_0"


# --- following the journey --------------------------------------------------


def test_progress_follows_the_bus(ovapi, clock):
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)
    ovapi.journeys[JOURNEY_ID] = underway(hoenderloo="PASSED", amaliapark="ARRIVED")

    tracker.update({})

    assert tracker.journeys[0]["next_stop"] == "Apeldoorn, Amaliapark"
    assert tracker.journeys[0]["stops_remaining"] == 2
    assert tracker.journeys[0]["trip_stop_status"] == "ARRIVED"


@pytest.mark.parametrize("status", ["ARRIVED", "PASSED"])
def test_bus_is_gone_once_it_reaches_the_last_stop(ovapi, clock, status):
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)
    ovapi.journeys[JOURNEY_ID] = underway("PASSED", "PASSED", status)

    tracker.update({})

    assert tracker.journeys == []


def test_configured_destination_ends_the_journey_earlier(ovapi, clock):
    tracker = make_tracker(ovapi, clock, destination_code="40550015")
    depart(tracker, clock)

    assert tracker.journeys[0]["arrival_stop"] == "Hoenderloo, Centrum"
    assert tracker.journeys[0]["expected_arrival"] == "15:22"
    assert tracker.journeys[0]["arrival_delay"] == 2
    assert tracker.journeys[0]["stops_remaining"] == 1

    ovapi.journeys[JOURNEY_ID] = underway(hoenderloo="ARRIVED")
    tracker.update({})

    assert tracker.journeys == []


def test_destination_that_is_not_on_the_route_falls_back_to_the_last_stop(ovapi, clock, caplog):
    tracker = make_tracker(ovapi, clock, destination_code="12345678")

    depart(tracker, clock)

    assert tracker.journeys[0]["arrival_stop"] == "Apeldoorn, Hoofdstraat"
    assert "12345678" in caplog.text


def test_bus_that_never_reports_arrival_is_dropped_after_a_quarter(ovapi, clock):
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)

    clock.time = at("15:56:00")  # expected at 15:41:29
    tracker.update({})
    assert len(tracker.journeys) == 1

    clock.time = at("15:57:00")
    tracker.update({})
    assert tracker.journeys == []


def test_last_known_progress_is_kept_when_ovapi_does_not_respond(ovapi, clock):
    tracker = make_tracker(ovapi, clock)
    depart(tracker, clock)
    ovapi.failing = True

    tracker.update({})

    assert tracker.journeys[0]["expected_arrival"] == "15:41"


def test_finished_bus_still_listed_as_passed_is_not_followed_again(ovapi, clock):
    tracker = make_tracker(ovapi, clock)
    passed = {STOP_KEY: bus_at_stop(TripStopStatus="PASSED")}
    ovapi.journeys[JOURNEY_ID] = underway("PASSED", "PASSED", "PASSED")
    tracker.update(passed)
    del ovapi.requested[:]

    tracker.update(passed)

    assert tracker.journeys == []
    assert ovapi.requested == []


def test_buses_are_ordered_by_arrival(ovapi, clock):
    ovapi.journeys["CXX_20261208_E108_1533_0"] = journey(
        journey_stop(22, "Apeldoorn, Hoofdstraat", "PLANNED", "15:08:00", "15:12:00",
                     JourneyNumber=1533, JourneyStopType="LAST"),
        journey_id="CXX_20261208_E108_1533_0")
    tracker = make_tracker(ovapi, clock)

    tracker.update({
        STOP_KEY: bus_at_stop(),
        "NL_20261208_E108_1533_0": bus_at_stop(JourneyNumber=1533),
    })
    tracker.update({})

    assert [j["journey_number"] for j in tracker.journeys] == [1533, 1535]


def test_progress_is_none_when_no_stop_after_the_origin_is_left():
    stops = [journey_stop(8, "Otterlo, Rotonde", "PASSED", "15:08:00", TimingPointCode=TPC)]

    assert journey_progress(stops, TPC, 8) is None


# --- the saved responses ----------------------------------------------------

SAVED_STOP_KEY = "NL_20261209_E108_1557_0"
SAVED_JOURNEY_ID = "CXX_20261209_E108_1557_0"


def leave_saved_stop(tracker, clock, passes):
    """Journey 1557 is expected to leave at 20:37:12 and is gone a minute later."""
    clock.time = datetime.fromisoformat("2026-12-09T20:37:00")
    tracker.update(passes)
    clock.time = datetime.fromisoformat("2026-12-09T20:38:00")
    tracker.update({key: stop for key, stop in passes.items() if key != SAVED_STOP_KEY})


def test_saved_journey_is_found_under_cxx_and_followed_to_the_last_stop(
        tpc_40360010_before_departure, journey_1557, clock):
    ovapi = FakeOvApi({SAVED_JOURNEY_ID: journey_1557})
    tracker = make_tracker(ovapi, clock)

    leave_saved_stop(tracker, clock, tpc_40360010_before_departure[TPC]["Passes"])

    assert ovapi.requested == [SAVED_STOP_KEY, SAVED_JOURNEY_ID]
    assert tracker.journeys == [
        {
            "line_name": "Bus 108 - Apeldoorn Station",
            "destination": "Apeldoorn Station",
            "transport_type": "Bus",
            "journey_number": 1557,
            "line_planning_number": "E108",
            "provider": "CXX",
            "journey_id": SAVED_JOURNEY_ID,
            "departed": "20:37",
            "arrival_stop": "Apeldoorn, Hoofdstraat",
            "expected_arrival": "21:02",
            "arrival_delay": -3,
            "next_stop": "Hoenderloo, Kronkelweg",
            "stops_remaining": 14,
            "trip_stop_status": "DRIVING",
        }
    ]


def test_saved_journey_followed_to_a_configured_stop(tpc_40360010_before_departure, journey_1557, clock):
    ovapi = FakeOvApi({SAVED_JOURNEY_ID: journey_1557})
    tracker = make_tracker(ovapi, clock, destination_code="40374002")

    leave_saved_stop(tracker, clock, tpc_40360010_before_departure[TPC]["Passes"])

    assert tracker.journeys[0]["arrival_stop"] == "Hoenderloo, Centrum"
    assert tracker.journeys[0]["expected_arrival"] == "20:42"
    assert tracker.journeys[0]["arrival_delay"] == 0
    assert tracker.journeys[0]["stops_remaining"] == 3


def test_other_bus_at_the_saved_stop_is_not_en_route(tpc_40360010_before_departure, journey_1557, clock):
    ovapi = FakeOvApi({SAVED_JOURNEY_ID: journey_1557})
    tracker = make_tracker(ovapi, clock)

    leave_saved_stop(tracker, clock, tpc_40360010_before_departure[TPC]["Passes"])

    assert [j["journey_number"] for j in tracker.journeys] == [1557]


# --- the sensor -------------------------------------------------------------


def make_enroute_sensor(ov_api, tracker, line_filter=CONF_LINE_FILTER):
    return OvApiEnrouteSensor(ov_api, "test_enroute", CONF_STOP_CODE, TPC, CONF_ROUTE_CODE, line_filter, tracker)


def test_sensor_counts_the_buses_en_route(ovapi, clock):
    ov_api = FakeOvApiData({TPC: {"Passes": {STOP_KEY: bus_at_stop()}}})
    sensor = make_enroute_sensor(ov_api, make_tracker(ovapi, clock))

    sensor.update(no_throttle=True)
    assert sensor.state == 0

    ov_api.result = json.dumps({TPC: {"Passes": {}}})
    clock.time = at("15:09:00")
    sensor.update(no_throttle=True)

    assert sensor.state == 1
    assert sensor.extra_state_attributes["journeys"][0]["expected_arrival"] == "15:41"


def test_sensor_ignores_lines_outside_the_line_filter(ovapi, clock):
    ov_api = FakeOvApiData({TPC: {"Passes": {STOP_KEY: bus_at_stop()}}})
    sensor = make_enroute_sensor(ov_api, make_tracker(ovapi, clock), line_filter="105, 107")

    sensor.update(no_throttle=True)
    ov_api.result = json.dumps({TPC: {"Passes": {}}})
    sensor.update(no_throttle=True)

    assert sensor.state == 0
    assert ovapi.requested == []


def test_sensor_keeps_following_when_the_stop_cannot_be_read(ovapi, clock):
    ov_api = FakeOvApiData({TPC: {"Passes": {STOP_KEY: bus_at_stop()}}})
    sensor = make_enroute_sensor(ov_api, make_tracker(ovapi, clock))
    sensor.update(no_throttle=True)
    ov_api.result = json.dumps({TPC: {"Passes": {}}})
    sensor.update(no_throttle=True)

    ov_api.result = "Impossible to get data from OvApi using timing point code."
    sensor.update(no_throttle=True)

    assert sensor.state == 1
