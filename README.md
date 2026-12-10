# Sensor providing Public Transport information from [OVapi](https://www.ovapi.nl) in Home Assistant

This is a sensor for Home Assistant, and it will retrieve departure information of a particular stop. The sensor returns the first upcoming departure.

![Lovelace Screenshot](./resources/img/preview.png)

## Installation

<details>

<summary>Install using the Home Assistant Marketplace (formerly HACS)</summary>

Home Assistant 2026.11 and newer ship HACS as the built-in Marketplace. On older versions the same steps apply in HACS.

- Go to Settings > Marketplace in Home Assistant (or HACS on older versions).
- Open the menu and choose 'Custom repositories'. Adding a custom repository requires a connected GitHub account.
- Add the following repository:
  - Repository: https://github.com/jlagerweij/Home-Assisant-Sensor-OvApi
  - Type: Integration
- Search for 'OvApi' and click on 'Download'.
- Restart Home Assistant and add the configuration to configuration.yaml, see the parameter descriptions below and refer to the examples.

</details>

<details>

<summary>Manual install</summary>

- Create the following folder structure: /config/custom_components/ovapi and place these [4 files](./custom_components/ovapi) there.
- Add the configuration to configuration.yaml, see the parameter descriptions below and refer to the examples.

### Custom updater:
```yaml
custom_updater:
  track:
    - components
  component_urls:
    - https://raw.githubusercontent.com/jlagerweij/Home-Assisant-Sensor-OvApi/main/custom_components.json
```

</details>


## Sensor options (there are two ways to use the sensor):

<details>

<summary>1. Using a stop_code</summary>

**Using a stop_code:** *(Please refer to the instructions below)*
- **platform: ovapi** *(required)* - The name of the sensor component.
- **name: line_6** - The name of the sensor in HASS
- **stop_code** *(int, e.g. 9505)* - A code created by the transport to identify the stop.
- **route_code** *(int, e.g. 32009505)* - A stop always has two routes, a route forth and back. This code configures the right route that you want of a public line destination.


### To find the stop_code (`stopareacode`) refer to the JSON response of: [v0.ovapi.nl/stopareacode](http://v0.ovapi.nl/stopareacode)
I've used the building JSON parser from Firefox, the search input is on the top right.

- Search in the response with a keyword of the stop or the line you want, eg: kastelenring
- The result:
```
9505:    <-- is the stop
  TimingPointName "Kastelenring"
```
- Browse the following Url: http://v0.ovapi.nl/stopareacode/9505 (replace 9505 with the code you've found!)
- Minimize the child keys beneath your stop_code, two keys should be returned (these are the route fourth and back).
- Open one of the keys and browse to stop_code/route_code/Passes
- This key holds all the stops currently available (this updates frequently)
- Open one of the stops
- Look for the key 'DestinationName50', this should hold the destination that you want. If this is the wrong way, then you should close the JSON output and open the other route code key.
- Note the route_code and the stop_code and place these values in the sensor configuration.

</details>

<details>

<summary>2. Using a Timing_Point_Code</summary>

**Using a Timing_Point_Code:** *(Please refer to the instructions below)*
- **platform: ovapi** *(required)* - The name of the sensor component.
- **name: line_6** - The name of the sensor in HASS
- **timing_point_code:** *(int, e.g. 10155690)* - A code created by the transport to identify the stop.

### Easy way to get a TimingPointCode is:

  - Go to https://www.openstreetmap.org/
  - Find your bus stop on the map
  - Switch to the Transport Layer
  - Turn on 'Map data'
  - Click the node
  - Look for the ref:IFOPT and see if the TimingPointCode is listed there

### Find the timing_point_code using OVapi 
I've used the building JSON parser from Firefox, the search input is on the top right.

- Go to [v0.ovapi.nl/line](http://v0.ovapi.nl/line)
- Search in the response with a keyword of the destination of the line, eg: Leyenburg
- The result of this should be a list of line identifiers, expand them and look for the one that has the correct value in `DestinationName50`. Copy the line identifier, e.g. HTM_6_2.
- Next, open the url: [http://v0.ovapi.nl/line/HTM_6_2](http://v0.ovapi.nl/line/HTM_6_2), this page lists all stops of the line. Search for your stop name, e.g. kastelenring.
- Find the TimingPointCode and use this as value in the sensor configuration.

</details>

**Either one of these are required for the sensor to function!**

**Optional parameters:**
- **show_future_departures:** *(int, max value is 50)* - The sensor always creates one sensor in Hass, this property can be configured with a value of 2-5. If this is configured, the component creates the configured number of sensors in HASS. These sensors contain future departments together with their delay if applicable.
- **line_filter** *(int, comma separated)* - You might bump into the fact that there are multiple lines that use the same stop, with this property you can filter all passes with the line number that you want.
- **track_enroute** *(true/false, default false)* - Creates an extra sensor, `<name>_enroute`, with the vehicles that have left the stop and are on their way to their destination. See 'Vehicles en route' below.
- **destination_timing_point_code** *(int, e.g. 40374002)* - The stop at which a vehicle en route counts as arrived, for example the stop where you get off. Without it a vehicle is followed to the last stop of its journey. Setting this also turns on `track_enroute`.
- **journey_data_owner** *(string, e.g. CXX)* - The owner code OvApi uses in the journey id of your line. Only needed when the en route sensor stays empty and the log says no journey was found.

<details>

<summary>Sensor configuration examples</summary>

### Sensor configuration examples
Create 1 sensor to show the next upcoming departure of a particular line
```yaml
sensor:
  - platform: ovapi
    name: Tram_6
    stop_code: 9595
    route_code: 32009505
```

Create a base sensor and 4 future sensors, this way you can display the time of 5 departures in total
```yaml
sensor:
  - platform: ovapi
    name: Tram_6
    stop_code: 9595
    route_code: 32009505
    show_future_departures: 4
```
Create a sensor using a timing_point_code and no extra's
```yaml
sensor:
  - platform: ovapi
    name: Tram_6
    timing_point_code: 31000226
```
Create 5 sensors using a timing_point_code and a line_filter, because there are multiple lines on that particular stop.
```yaml
sensor:
  - platform: ovapi
    name: Tram_6
    timing_point_code: 31000226
    line_filter: 2, 6
    show_future_departures: 4
```

</details>

<details>

<summary>Vehicles en route</summary>

### Vehicles en route
OvApi removes a vehicle from a stop as soon as it has departed. With `track_enroute: true` the vehicle is followed after that, until it reaches its destination:

```yaml
sensor:
  - platform: ovapi
    name: Bus_108
    timing_point_code: 40360010
    line_filter: 108
    show_future_departures: 4
    track_enroute: true
    destination_timing_point_code: 40374002
```

This adds the sensor `sensor.bus_108_enroute`. Its state is the number of vehicles en route, its `journeys` attribute lists them, the one that arrives first on top:

| Field | Example | Description |
| --- | --- | --- |
| `line_name` | Bus 108 - Apeldoorn Station | Same as the `line_name` of the departure sensors. |
| `departed` | 20:37 | When the vehicle left the stop. |
| `arrival_stop` | Hoenderloo, Centrum | The stop the vehicle is followed to. |
| `expected_arrival` | 20:42 | When it is expected there. |
| `arrival_delay` | 2 | Minutes late (or, when negative, early) at that stop. |
| `next_stop` | Hoenderloo, Kronkelweg | The first stop the vehicle has not passed yet. |
| `stops_remaining` | 3 | Stops to go, the arrival stop included. |
| `trip_stop_status` | DRIVING | Status OvApi reports for the next stop. |
| `provider`, `journey_id` | CXX, CXX_20261209_E108_1557_0 | The owner code and id under which OvApi serves the journey. |

A vehicle leaves the list when it arrives at, or has passed, the arrival stop. If OvApi never reports the arrival, it is removed 15 minutes after the expected arrival.

Good to know:
- The journey of a vehicle is not always published under the owner code its stop uses: a bus listed as `NL_20261209_E108_1557_0` at the stop is found at `/journey/CXX_20261209_E108_1557_0`. The sensor tries the common owner codes and remembers which one works for a line. If none works, a warning is logged and you can set `journey_data_owner`.
- Following costs one extra request per minute for every vehicle en route.
- The list is kept in memory: after a restart of Home Assistant, vehicles that were en route at that moment are no longer shown.
- The [departure table template](#departure-table-template) shows the vehicles en route above the upcoming departures.

</details>

<details>

<summary>Lovelace card example:</summary>

### Lovelace card example:
```yaml
type: picture-elements
elements:
  - type: state-label
    entity: sensor.tram_23
    attribute: name
    icon: mdi:tram
    style:
      top: 25%
      left: 10%
      '--paper-item-icon-color': white
  - type: state-icon
    entity: sensor.tram_23_future_4_templated
    icon: mdi:tram
    style:
      top: 65%
      left: 10%
      '--paper-item-icon-color': white
  - type: state-label
    entity: sensor.tram_23_templated
    style:
      top: 85%
      left: 10%
  - type: state-label
    entity: sensor.tram_23_future_1_templated
    style:
      top: 85%
      left: 25%
  - type: state-label
    entity: sensor.tram_23_future_2_templated
    style:
      top: 85%
      left: 40%
  - type: state-label
    entity: sensor.tram_23_future_3_templated
    style:
      top: 85%
      left: 55%
  - type: state-label
    entity: sensor.tram_23_future_4_templated
    style:
      top: 85%
      left: 70%
```

</details>

<details>

<summary>Departure table template (Markdown card):</summary>

### Departure table template
[ovapi.jinja](./ovapi.jinja) contains a `journey_card` macro that renders a table with the line and departure time of a sensor and its future sensors (up to 5). Delays are shown next to the time, and each row links to the journey on drgl.nl.

- Copy `ovapi.jinja` to `/config/custom_templates/` (create the folder if it does not exist). Home Assistant only loads files ending in `.jinja` from this folder.
- Run the action `homeassistant.reload_custom_templates` from Developer Tools > Actions. This loads the file without restarting Home Assistant; run it again after every change to the file.
- Use the macro in a Markdown card, passing the sensor name without the `sensor.` prefix:

```yaml
type: markdown
content: |-
  {% from 'ovapi.jinja' import journey_card %}
  {{ journey_card('tram_6') }}
```

When the sensor has `track_enroute` turned on, the vehicles en route are listed first, as 'en route, arrives 20:42 +2m'.

The journey link uses the `provider` attribute of the sensor. To use a different provider code in the link, pass it as second argument: `{{ journey_card('tram_6', 'HTM') }}`.

</details>

### Note and credits
- [Petro](https://community.home-assistant.io/u/petro/summary) - For extensive help at coding the sensor templates.
- [Robban](https://github.com/Kane610) - A lot of basic help with the Python code.
- [Danito](https://github.com/danito/HA-Config/blob/master/custom_components/sensor/stib.py) - I started with his script, learned a lot of it
- [pippyn](https://github.com/pippyn) - Huge contributions and a lot of bugfixes, thanks mate!
- [rolfberkenbosch](https://github.com/rolfberkenbosch/) - For a start of the timing_point_code documentation.
- [IIIdefconIII](https://github.com/IIIdefconIII/) - Some minor contributions to add the custom updater and updating the readme.
- [Paul-dH](https://github.com/Paul-dH/Home-Assisant-Sensor-OvApi) - For the initial development of the sensor and the documentation.


