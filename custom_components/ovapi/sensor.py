from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import logging
import operator
import json
import itertools
import http.client

import voluptuous as vol

from homeassistant.components.sensor import PLATFORM_SCHEMA
from homeassistant.const import (CONF_NAME, STATE_UNKNOWN)
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers.entity import Entity
from homeassistant.util import Throttle

import homeassistant.helpers.config_validation as cv

from .enroute import EnrouteTracker, JourneyFetchError

__version__ = '1.5.6'

_LOGGER = logging.getLogger(__name__)
_RESOURCE = 'v0.ovapi.nl'

CONF_STOP_CODE = 'stop_code'
CONF_TIMING_POINT_CODE = 'timing_point_code'
CONF_ROUTE_CODE = 'route_code'
CONF_SHOW_FUTURE_DEPARTURES = 'show_future_departures'
CONF_LINE_FILTER = 'line_filter'
CONF_DATE_FORMAT = 'date_format'
CONF_TRACK_ENROUTE = 'track_enroute'
CONF_DESTINATION_TIMING_POINT_CODE = 'destination_timing_point_code'
CONF_JOURNEY_DATA_OWNER = 'journey_data_owner'
CONF_CREDITS = 'Data provided by v0.ovapi.nl'

DEFAULT_NAME = 'Line info'
DEFAULT_DATE_FORMAT = "%y-%m-%dT%H:%M:%S"
DEFAULT_SHOW_FUTURE_DEPARTURES = 0

ATTR_NAME = 'name'
ATTR_STOP_CODE = 'stop_code'
ATTR_ROUTE_CODE = 'route_code'
ATTR_TIMING_POINT_CODE = 'timing_point_code'
ATTR_LINE_FILTER = 'line_filter'
ATTR_ICON = 'icon'
ATTR_DESTINATION = 'destination'
ATTR_PROVIDER = 'provider'
ATTR_TRANSPORT_TYPE = 'transport_type'
ATTR_LINE_NAME = 'line_name'
ATTR_STOP_NAME = 'stop_name'
ATTR_JOURNEY_NUMBER = 'journey_number'
ATTR_LINE_PLANNING_NUMBER = "line_planning_number"
ATTR_TRIP_STOP_STATUS = "trip_stop_status"
ATTR_DEPARTURE = 'departure'
ATTR_DELAY = 'delay'
ATTR_DEPARTURES = 'departures'
ATTR_UPDATE_CYCLE = 'update_cycle'
ATTR_CREDITS = 'credits'
ATTR_DESTINATION_TIMING_POINT_CODE = 'destination_timing_point_code'
ATTR_JOURNEYS = 'journeys'

MIN_TIME_BETWEEN_UPDATES = timedelta(seconds=60)
JOURNEY_TIMEOUT = 5
OVAPI_TIMEZONE = 'Europe/Amsterdam'

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend({
    vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
    vol.Optional(CONF_STOP_CODE, default=CONF_STOP_CODE): cv.string,
    vol.Optional(CONF_TIMING_POINT_CODE, default=CONF_TIMING_POINT_CODE): cv.string,
    vol.Optional(CONF_ROUTE_CODE, default=CONF_ROUTE_CODE): cv.string,
    vol.Optional(CONF_LINE_FILTER, default=CONF_LINE_FILTER): cv.string,
    vol.Optional(CONF_SHOW_FUTURE_DEPARTURES, default=DEFAULT_SHOW_FUTURE_DEPARTURES): cv.positive_int,
    vol.Optional(CONF_DATE_FORMAT, default=DEFAULT_DATE_FORMAT): cv.string,
    vol.Optional(CONF_TRACK_ENROUTE, default=False): cv.boolean,
    vol.Optional(CONF_DESTINATION_TIMING_POINT_CODE): cv.string,
    vol.Optional(CONF_JOURNEY_DATA_OWNER): cv.string,
})


def setup_platform(hass, config, add_entities, discovery_info=None):

    name = config.get(CONF_NAME)
    stop_code = config.get(CONF_STOP_CODE)
    timing_point_code = config.get(CONF_TIMING_POINT_CODE)
    route_code = config.get(CONF_ROUTE_CODE)
    future_departures = config.get(CONF_SHOW_FUTURE_DEPARTURES)
    line_filter = config.get(CONF_LINE_FILTER)

    ov_api = OvApiData(stop_code, timing_point_code)

    ov_api.update()

    if ov_api is None:
        raise PlatformNotReady

    sensors = []

    for counter in range(future_departures + 1):
        if counter == 0:
            sensors.append(OvApiSensor(ov_api, name, stop_code, timing_point_code, route_code, line_filter, counter))
        else:
            sensors.append(OvApiSensor(ov_api, (name + "_future_" + str(counter)), stop_code, timing_point_code,
                                       route_code, line_filter, counter))

    destination_code = config.get(CONF_DESTINATION_TIMING_POINT_CODE)
    if config.get(CONF_TRACK_ENROUTE) or destination_code is not None:
        tracker = EnrouteTracker(fetch_journey, ovapi_now, destination_code, config.get(CONF_JOURNEY_DATA_OWNER))
        sensors.append(OvApiEnrouteSensor(ov_api, name + "_enroute", stop_code, timing_point_code, route_code,
                                          line_filter, tracker))

    add_entities(sensors, True)


def format_delay(delay, separator=""):
    """Format a delay in minutes as ' +5m' (late) or ' -1m' (early)."""
    sign = "+" if delay > 0 else "-"
    return " " + sign + separator + str(abs(delay)) + "m"


def ovapi_now():
    """The current time as OvApi writes it: Dutch local time, without tzinfo."""
    try:
        return datetime.now(ZoneInfo(OVAPI_TIMEZONE)).replace(tzinfo=None)
    except ZoneInfoNotFoundError:
        return datetime.now()


def fetch_journey(journey_id):
    """Return the response of /journey/<journey_id>, None when OvApi has no such journey."""
    connection = http.client.HTTPConnection(_RESOURCE, timeout=JOURNEY_TIMEOUT)
    try:
        connection.request("GET", "/journey/" + journey_id,
                           headers={'cache-control': "no-cache", 'accept': "application/json"})
        response = connection.getresponse()
        body = response.read().decode('utf-8')
    except (http.client.HTTPException, OSError) as error:
        raise JourneyFetchError(str(error)) from error
    finally:
        connection.close()

    if response.status >= 500:
        raise JourneyFetchError("HTTP " + str(response.status))
    if response.status != 200:
        return None
    try:
        return json.loads(body)
    except ValueError:
        return None


def select_passes(result, stop_code, timing_point_code, route_code, line_filter):
    """Return the passes of the configured stop and lines, None when the response is unusable."""
    try:
        data = json.loads(result)
        if stop_code != CONF_STOP_CODE and stop_code is not None:
            passes = data[stop_code][route_code]['Passes']
        else:
            passes = data[timing_point_code]['Passes']
        if line_filter != ATTR_LINE_FILTER:
            lines = line_filter.split(", ")
            passes = {key: stop for key, stop in passes.items() if stop.get('LinePublicNumber') in lines}
        return dict(passes)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class OvApiSensor(Entity):
    def __init__(self, ov_api, name, stop_code, timing_point_code, route_code, line_filter, counter):
        self._json_data = ov_api
        self._name = name
        self._stop_code = stop_code
        self._timing_point_code = timing_point_code
        self._route_code = route_code
        self._line_filter = line_filter
        self._sensor_number = counter
        self._icon = None
        self._destination = None
        self._provider = None
        self._transport_type = None
        self._line_name = None
        self._stop_name = None
        self._journey_number = None
        self._line_planning_number = None
        self._departure = None
        self._delay = None
        self._departures = None
        self._trip_stop_status = None
        self._state = None

    @property
    def name(self):
        """Return the name of the sensor."""
        return self._name

    @property
    def icon(self):
        return self._icon

    @property
    def destination(self):
        return self._destination

    @property
    def provider(self):
        return self._provider

    @property
    def transport_type(self):
        return self._transport_type

    @property
    def line_name(self):
        return self._line_name

    @property
    def stop_name(self):
        return self._stop_name

    @property
    def journey_number(self):
        return self._journey_number

    @property
    def line_planning_number(self):
        return self._line_planning_number

    @property
    def trip_stop_status(self):
        return self._trip_stop_status

    @property
    def departure(self):
        return self._departure

    @property
    def delay(self):
        return self._delay

    @property
    def departures(self):
        return self._departures

    @property
    def state(self):
        return self._state

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        if self._line_filter == ATTR_LINE_FILTER:
            filter = None
        else:
            filter = self._line_filter
        if self._sensor_number == 0:
            return{
                ATTR_NAME: self._name,
                ATTR_STOP_CODE: self._stop_code,
                ATTR_TIMING_POINT_CODE: self._timing_point_code,
                ATTR_ROUTE_CODE: self._route_code,
                ATTR_LINE_FILTER: filter,
                ATTR_ICON: self._icon,
                ATTR_DESTINATION: self._destination,
                ATTR_PROVIDER: self._provider,
                ATTR_TRANSPORT_TYPE: self._transport_type,
                ATTR_LINE_NAME: self._line_name,
                ATTR_STOP_NAME: self._stop_name,
                ATTR_JOURNEY_NUMBER: self._journey_number,
                ATTR_LINE_PLANNING_NUMBER: self._line_planning_number,
                ATTR_TRIP_STOP_STATUS: self._trip_stop_status,
                ATTR_DEPARTURE: self._departure,
                ATTR_DELAY: self._delay,
                ATTR_DEPARTURES: self._departures,
                ATTR_UPDATE_CYCLE: str(MIN_TIME_BETWEEN_UPDATES.seconds) + ' seconds',
                ATTR_CREDITS: CONF_CREDITS
            }
        else:
            return {
                ATTR_NAME: self._name,
                ATTR_STOP_CODE: self._stop_code,
                ATTR_TIMING_POINT_CODE: self._timing_point_code,
                ATTR_ROUTE_CODE: self._route_code,
                ATTR_LINE_FILTER: filter,
                ATTR_ICON: self._icon,
                ATTR_DESTINATION: self._destination,
                ATTR_PROVIDER: self._provider,
                ATTR_TRANSPORT_TYPE: self._transport_type,
                ATTR_LINE_NAME: self._line_name,
                ATTR_STOP_NAME: self._stop_name,
                ATTR_JOURNEY_NUMBER: self._journey_number,
                ATTR_LINE_PLANNING_NUMBER: self._line_planning_number,
                ATTR_DEPARTURE: self._departure,
                ATTR_DELAY: self._delay,
                ATTR_TRIP_STOP_STATUS: self._trip_stop_status,
                ATTR_UPDATE_CYCLE: str(MIN_TIME_BETWEEN_UPDATES.seconds) + ' seconds',
                ATTR_CREDITS: CONF_CREDITS
            }
    def update(self):
        """Get the latest data from the OvApi."""
        self._json_data.update()

        data = json.loads(self._json_data.result)

        stops = {}

        if self._stop_code != CONF_STOP_CODE and self._stop_code is not None:
            self._timing_point_code = None
            stops = itertools.islice(data[self._stop_code][self._route_code]['Passes'].values(), 50)
        elif self._timing_point_code != CONF_TIMING_POINT_CODE and self._timing_point_code is not None:
            self._stop_code = None
            stops = itertools.islice(data[self._timing_point_code]['Passes'].values(), 50)
        else:
            _LOGGER.error("Impossible to get data from OvApi, no stop code and no timing point code!")

        stops_list = []
        for stop in stops:
            if (self._line_filter == ATTR_LINE_FILTER or stop['LinePublicNumber'] in self._line_filter.split(", ")) and (stop['JourneyStopType'] != 'LAST'):
                target_departure_time = datetime.strptime(stop['TargetDepartureTime'], "%Y-%m-%dT%H:%M:%S")
                expected_arrival_time = datetime.strptime(stop['ExpectedDepartureTime'], "%Y-%m-%dT%H:%M:%S")
                calculate_delay = expected_arrival_time - target_departure_time
                delay = round(calculate_delay.total_seconds() / 60)

                stops_item = {
                    "destination": stop['DestinationName50'],
                    "provider": stop['DataOwnerCode'],
                    "transport_type": stop['TransportType'].title(),
                    "line_name": stop['TransportType'].title() + ' ' + stop['LinePublicNumber'] + ' - ' +
                                 stop['DestinationName50'],
                    "stop_name": stop['TimingPointName'],
                    "journey_number": stop['JourneyNumber'],
                    "line_planning_number": stop['LinePlanningNumber'],
                    "TargetDepartureTime": target_departure_time.time(),
                    "TargetDepartureDateTime": target_departure_time,
                    "ExpectedArrivalTime": expected_arrival_time.time(),
                    "trip_stop_status": stop.get('TripStopStatus', STATE_UNKNOWN),
                    "Delay": delay
                }

                stops_list.append(stops_item)

        if data is None:
            self._departure = STATE_UNKNOWN
            self._delay = STATE_UNKNOWN
            self._departures = STATE_UNKNOWN
            self._state = STATE_UNKNOWN
        else:
            if self._sensor_number >= len(stops_list):
                self._departure = STATE_UNKNOWN
                self._delay = STATE_UNKNOWN
                self._departures = STATE_UNKNOWN
                self._state = STATE_UNKNOWN
            else:
                stops_list.sort(key=operator.itemgetter('TargetDepartureDateTime'))

                self._destination = stops_list[self._sensor_number]["destination"]
                self._provider = stops_list[self._sensor_number]["provider"]
                self._transport_type = stops_list[self._sensor_number]["transport_type"]
                self._line_name = stops_list[self._sensor_number]["line_name"]
                self._stop_name = stops_list[self._sensor_number]["stop_name"]
                self._journey_number = stops_list[self._sensor_number]["journey_number"]
                self._line_planning_number = stops_list[self._sensor_number]["line_planning_number"]
                self._trip_stop_status = stops_list[self._sensor_number]["trip_stop_status"]

                self._departure = stops_list[self._sensor_number]["TargetDepartureTime"].strftime('%H:%M')
                self._delay = str(stops_list[self._sensor_number]["Delay"])

                if self._sensor_number == 0:
                    departure_list = []
                    next_stops_list = stops_list[1:]

                    for counter, stop in enumerate(next_stops_list):
                        if counter <= 11:
                            if next_stops_list[counter]["Delay"] == 0:
                                departure_list.append(next_stops_list[counter]["TargetDepartureTime"].strftime('%H:%M'))
                            else:
                                departure_list.append(next_stops_list[counter]["TargetDepartureTime"].strftime('%H:%M') +
                                                      format_delay(next_stops_list[counter]["Delay"], " "))
                    self._departures = departure_list

                    if stops_list[self._sensor_number]["Delay"] == 0:
                        self._state = self._departure
                    else:
                        self._state = stops_list[self._sensor_number]["ExpectedArrivalTime"].strftime('%H:%M')
                else:
                    if stops_list[self._sensor_number]["Delay"] == 0:
                        self._state = self._departure
                    else:
                        self._state = self._departure + format_delay(stops_list[self._sensor_number]["Delay"])

        if self._transport_type == "Tram":
            self._icon = 'mdi:train'
        if self._transport_type == "Bus":
            self._icon = 'mdi:bus'
        if self._transport_type == "Metro":
            self._icon = 'mdi:subway-variant'


class OvApiEnrouteSensor(Entity):
    """The vehicles that have left the stop and are on their way to the destination."""

    def __init__(self, ov_api, name, stop_code, timing_point_code, route_code, line_filter, tracker):
        self._json_data = ov_api
        self._name = name
        self._stop_code = stop_code
        self._timing_point_code = timing_point_code
        self._route_code = route_code
        self._line_filter = line_filter
        self._tracker = tracker
        self._destination_timing_point_code = tracker.destination_code
        self._journeys = []

    @property
    def name(self):
        return self._name

    @property
    def icon(self):
        return 'mdi:bus-marker'

    @property
    def state(self):
        """The number of vehicles en route."""
        return len(self._journeys)

    @property
    def journeys(self):
        return self._journeys

    @property
    def extra_state_attributes(self):
        return {
            ATTR_NAME: self._name,
            ATTR_DESTINATION_TIMING_POINT_CODE: self._destination_timing_point_code,
            ATTR_JOURNEYS: self._journeys,
            ATTR_UPDATE_CYCLE: str(MIN_TIME_BETWEEN_UPDATES.seconds) + ' seconds',
            ATTR_CREDITS: CONF_CREDITS
        }

    @Throttle(MIN_TIME_BETWEEN_UPDATES)
    def update(self):
        """Compare the stop with the previous update and follow the vehicles that left."""
        try:
            self._json_data.update()
        except OSError:
            # The stop could not be read: only refresh the journeys already en route.
            passes = None
        else:
            passes = select_passes(self._json_data.result, self._stop_code, self._timing_point_code,
                                   self._route_code, self._line_filter)
        self._tracker.update(passes)
        self._journeys = self._tracker.journeys


class OvApiData:
    def __init__(self, stop_code, timing_point_code):
        self._resource = _RESOURCE
        self._stop_code = stop_code
        self._timing_point_code = timing_point_code
        self.result = ""
        self._headers = {
            'cache-control': "no-cache",
            'accept': "application/json"
        }

    @Throttle(MIN_TIME_BETWEEN_UPDATES)
    def update(self):
        if self._stop_code == CONF_STOP_CODE and self._timing_point_code == CONF_TIMING_POINT_CODE:
            _LOGGER.error("Impossible to get data from OvApi, no stop code and no timing point code.")
            self.result = "Impossible to get data from OvApi, no stop code and no timing point code."
        elif self._stop_code != CONF_STOP_CODE:
            try:
                response = http.client.HTTPConnection(self._resource, timeout=1)
                response.request("GET", "/stopareacode/" + self._stop_code, headers = self._headers)
                result = response.getresponse()
                self.result = result.read().decode('utf-8')
            except http.client.HTTPException:
                _LOGGER.error("Impossible to get data from OvApi using stop code.")
                self.result = "Impossible to get data from OvApi using stop code."
        else:
            try:
                response = http.client.HTTPConnection(self._resource, timeout=1)
                response.request("GET", "/tpc/" + self._timing_point_code, headers = self._headers)
                result = response.getresponse()
                self.result = result.read().decode('utf-8')
            except http.client.HTTPException:
                _LOGGER.error("Impossible to get data from OvApi using timing point code.")
                self.result = "Impossible to get data from OvApi using timing point code."
