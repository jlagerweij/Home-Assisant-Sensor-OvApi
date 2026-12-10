"""Follow vehicles that have left the stop until they reach their destination.

OvApi drops a vehicle from the response of a stop as soon as it has departed.
The journey itself stays available on /journey/<id>, so the tracker remembers
which journeys were at the stop, notices when one leaves and then follows it
on the journey endpoint.

The journey id is not always the key the stop uses: a pass listed as
NL_20261208_E108_1535_0 is served as /journey/CXX_20261208_E108_1535_0. Nothing
in the pass names that other owner, so the tracker tries a list of candidates
and remembers which one answered for the line.

This module does not import Home Assistant, the sensor passes in the function
that fetches a journey.
"""
from datetime import datetime, timedelta
import logging

_LOGGER = logging.getLogger(__name__)

# A pass that disappears from the stop counts as departed when it was expected
# to leave no later than this far from now. Anything further away was removed
# for another reason, such as a cancellation.
DEPARTURE_WINDOW = timedelta(minutes=3)
# A journey that never reports its arrival is dropped this long after it was
# expected to arrive.
ARRIVAL_GRACE = timedelta(minutes=15)
# After no owner code answered for a line, wait this long before trying again.
RESOLVE_RETRY = timedelta(minutes=30)
# Finished journeys are remembered this long, so a pass that lingers at the
# stop as PASSED is not picked up a second time.
FINISHED_MEMORY = timedelta(hours=6)

# Owner codes tried when neither the key of the pass nor its DataOwnerCode
# gives a journey. Not exhaustive: `journey_data_owner` covers the rest.
KNOWN_DATA_OWNERS = (
    "CXX", "ARR", "QBUZZ", "HTM", "GVB", "RET", "EBS", "KEOLIS", "SYNTUS", "VTN", "TCR", "GVU",
)

STATUS_ARRIVED = "ARRIVED"
STATUS_PASSED = "PASSED"
STATUS_CANCEL = "CANCEL"
STOP_TYPE_LAST = "LAST"

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S"


class JourneyFetchError(Exception):
    """The journey could not be fetched, for example because of a timeout.

    Different from a journey that does not exist, for which the fetch function
    returns None.
    """


def parse_time(value):
    """Parse a local OvApi timestamp, None when it is missing or malformed."""
    try:
        return datetime.strptime(value, _TIME_FORMAT)
    except (TypeError, ValueError):
        return None


def journey_identity(stop):
    """What identifies a journey, whichever owner code its id starts with."""
    return (
        str(stop.get("OperationDate")),
        str(stop.get("LinePlanningNumber")),
        str(stop.get("JourneyNumber")),
        str(stop.get("FortifyOrderNumber", 0)),
    )


def journey_id(owner, identity):
    """Build the id of /journey/<id>, such as CXX_20261208_E108_1535_0."""
    operation_date, line, journey, fortify = identity
    return "_".join((owner, operation_date.replace("-", ""), line, journey, fortify))


def _order(stop):
    try:
        return int(stop.get("UserStopOrderNumber"))
    except (TypeError, ValueError):
        return 0


def _minutes(delta):
    return round(delta.total_seconds() / 60)


def journey_stops(response, identity):
    """Return the stops of a journey response, ordered along the route.

    Returns None when the response is not this journey, so a wrong owner code
    is never mistaken for the right one.
    """
    if not isinstance(response, dict):
        return None
    for journey in response.values():
        stops = journey.get("Stops") if isinstance(journey, dict) else None
        if not isinstance(stops, dict):
            continue
        stops = [stop for stop in stops.values() if isinstance(stop, dict)]
        if stops and all(journey_identity(stop) == identity for stop in stops):
            return sorted(stops, key=_order)
    return None


def journey_progress(stops, origin_code, origin_order, destination_code=None):
    """Work out how far a journey is from its destination.

    `stops` may hold only part of the route: OvApi does not always return the
    stops a vehicle has long passed. Returns None when no stop after the origin
    is left, which means the journey is over.
    """
    for stop in stops:
        if str(stop.get("TimingPointCode")) == str(origin_code):
            origin_order = _order(stop)
            break
    ahead = [stop for stop in stops if origin_order is None or _order(stop) > origin_order]
    if not ahead:
        return None

    destination = None
    if destination_code is not None:
        destination = next(
            (stop for stop in ahead if str(stop.get("TimingPointCode")) == str(destination_code)), None)
    destination_found = destination is not None
    if destination is None:
        destination = next(
            (stop for stop in ahead if stop.get("JourneyStopType") == STOP_TYPE_LAST), ahead[-1])

    until_destination = [stop for stop in ahead if _order(stop) <= _order(destination)]
    remaining = [stop for stop in until_destination if stop.get("TripStopStatus") != STATUS_PASSED]
    next_stop = remaining[0] if remaining else destination
    # Also arrived when a stop beyond the destination was reached: the status
    # of the destination itself is not always updated.
    arrived = any(
        stop.get("TripStopStatus") in (STATUS_ARRIVED, STATUS_PASSED)
        for stop in ahead if _order(stop) >= _order(destination))

    target = parse_time(destination.get("TargetArrivalTime"))
    expected = parse_time(destination.get("ExpectedArrivalTime")) or target
    return {
        "destination_found": destination_found,
        "arrived": arrived,
        "arrival_stop": destination.get("TimingPointName"),
        "expected_arrival": expected,
        "arrival_delay": _minutes(expected - target) if expected and target else None,
        "next_stop": next_stop.get("TimingPointName"),
        "stops_remaining": len(remaining),
        "trip_stop_status": next_stop.get("TripStopStatus"),
    }


class _Journey:
    """One vehicle that has left the stop."""

    def __init__(self, identity, key, stop, departed):
        self.identity = identity
        self.key = key
        self.stop = stop
        self.departed = departed
        self.owner = None
        self.progress = None
        self.destination_seen = False

    @property
    def line(self):
        return (self.key.split("_")[0], self.identity[1])

    def deadline(self):
        expected = self.progress["expected_arrival"] if self.progress else None
        return (expected or self.departed) + ARRIVAL_GRACE

    def as_dict(self):
        stop = self.stop
        progress = self.progress or {}
        expected = progress.get("expected_arrival")
        transport_type = str(stop.get("TransportType", "")).title()
        return {
            "line_name": "{} {} - {}".format(
                transport_type, stop.get("LinePublicNumber"), stop.get("DestinationName50")),
            "destination": stop.get("DestinationName50"),
            "transport_type": transport_type,
            "journey_number": stop.get("JourneyNumber"),
            "line_planning_number": stop.get("LinePlanningNumber"),
            "provider": self.owner,
            "journey_id": journey_id(self.owner, self.identity) if self.owner else None,
            "departed": self.departed.strftime("%H:%M"),
            "arrival_stop": progress.get("arrival_stop"),
            "expected_arrival": expected.strftime("%H:%M") if expected else None,
            "arrival_delay": progress.get("arrival_delay"),
            "next_stop": progress.get("next_stop"),
            "stops_remaining": progress.get("stops_remaining"),
            "trip_stop_status": progress.get("trip_stop_status"),
        }


class EnrouteTracker:
    """Keeps the list of vehicles between the stop and their destination.

    `fetch_journey(journey_id)` returns the parsed response of
    /journey/<journey_id>, None when there is no such journey, and raises
    JourneyFetchError when the request itself failed. `now()` returns the
    current time in the timezone OvApi uses, without tzinfo.
    """

    def __init__(self, fetch_journey, now, destination_code=None, data_owner=None):
        self._fetch_journey = fetch_journey
        self._now = now
        self._destination_code = destination_code
        self._data_owner = data_owner
        self._seen = {}
        self._enroute = {}
        self._finished = {}
        self._line_owner = {}
        self._unresolved = {}
        self._warned_destination = False

    @property
    def destination_code(self):
        return self._destination_code

    @property
    def journeys(self):
        """The vehicles en route, the one that arrives first on top."""
        ordered = sorted(
            self._enroute.values(),
            key=lambda journey: (journey.deadline(), journey.departed))
        return [journey.as_dict() for journey in ordered]

    def update(self, passes):
        """Process the passes now listed at the stop and refresh the journeys.

        Pass None when the stop could not be read: the journeys already en
        route are refreshed, and nothing is taken to have departed.
        """
        now = self._now()
        if passes is not None:
            self._compare_with_previous(passes, now)
        self._refresh(now)

    def _compare_with_previous(self, passes, now):
        current = {}
        for key, stop in passes.items():
            if stop.get("JourneyStopType") != STOP_TYPE_LAST:
                current[journey_identity(stop)] = (key, stop)

        for identity, (key, stop) in current.items():
            if stop.get("TripStopStatus") == STATUS_PASSED:
                # Still listed, but already gone.
                self._start(identity, key, stop, now)
            else:
                # Back at the stop, so it has not left after all.
                self._enroute.pop(identity, None)

        for identity, (key, stop) in self._seen.items():
            if identity not in current and self._has_departed(stop, now):
                self._start(identity, key, stop, now)

        self._seen = current
        self._finished = {
            identity: finished for identity, finished in self._finished.items()
            if now - finished < FINISHED_MEMORY
        }

    @staticmethod
    def _has_departed(stop, now):
        status = stop.get("TripStopStatus")
        if status == STATUS_CANCEL:
            return False
        if status in (STATUS_ARRIVED, STATUS_PASSED):
            return True
        expected = parse_time(stop.get("ExpectedDepartureTime"))
        return expected is not None and expected <= now + DEPARTURE_WINDOW

    def _start(self, identity, key, stop, now):
        if identity in self._enroute or identity in self._finished:
            return
        departed = min(parse_time(stop.get("ExpectedDepartureTime")) or now, now)
        self._enroute[identity] = _Journey(identity, key, stop, departed)

    def _refresh(self, now):
        for identity, journey in list(self._enroute.items()):
            try:
                stops = self._load(journey, now)
            except JourneyFetchError as error:
                # Keep what is known and try again on the next update.
                _LOGGER.debug("Could not fetch journey %s: %s", journey.key, error)
                finished = False
            else:
                finished = stops is None or self._update_progress(journey, stops)
            if finished or now > journey.deadline():
                del self._enroute[identity]
                self._finished[identity] = now

    def _load(self, journey, now):
        """Fetch the stops of a journey, None when OvApi does not have it."""
        tried = None
        if journey.owner is not None:
            stops = self._fetch_stops(journey.owner, journey.identity)
            if stops is not None:
                return stops
            # The id stopped answering: look for the journey under another owner.
            tried = journey.owner
            journey.owner = None
            self._line_owner.pop(journey.line, None)

        unresolved_since = self._unresolved.get(journey.line)
        if unresolved_since is not None and now - unresolved_since < RESOLVE_RETRY:
            return None

        for owner in self._candidate_owners(journey):
            if owner == tried:
                continue
            stops = self._fetch_stops(owner, journey.identity)
            if stops is not None:
                journey.owner = owner
                self._line_owner[journey.line] = owner
                self._unresolved.pop(journey.line, None)
                return stops

        self._unresolved[journey.line] = now
        _LOGGER.warning(
            "No journey found on OvApi for %s, vehicles of line %s are not followed after departure. "
            "Set journey_data_owner if you know the owner code of the journey.",
            journey.key, journey.identity[1])
        return None

    def _candidate_owners(self, journey):
        candidates = [
            self._line_owner.get(journey.line),
            self._data_owner,
            journey.key.split("_")[0],
            journey.stop.get("DataOwnerCode"),
        ]
        candidates.extend(KNOWN_DATA_OWNERS)
        return list(dict.fromkeys(owner for owner in candidates if owner))

    def _fetch_stops(self, owner, identity):
        return journey_stops(self._fetch_journey(journey_id(owner, identity)), identity)

    def _update_progress(self, journey, stops):
        """Store the progress of a journey, True when it has arrived."""
        stop = journey.stop
        progress = journey_progress(
            stops, stop.get("TimingPointCode"), stop.get("UserStopOrderNumber"), self._destination_code)
        if progress is None:
            return True
        if progress["destination_found"]:
            journey.destination_seen = True
        elif self._destination_code is not None:
            if journey.destination_seen:
                # OvApi no longer returns the destination stop: it was passed.
                return True
            if not self._warned_destination:
                self._warned_destination = True
                _LOGGER.warning(
                    "Stop %s is not on the route of %s after this stop, following it to the last stop instead.",
                    self._destination_code, journey.key)
        journey.progress = progress
        return progress["arrived"]
