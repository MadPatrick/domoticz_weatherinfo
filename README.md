# Domoticz Weather Info

A Domoticz plugin that shows the rain forecast and the current weather from
Buienradar. It creates and updates 3 devices automatically.

## What does this plugin do

The plugin reads the Buienradar `raintext` feed for your latitude/longitude
(rain radar for the next 2 hours, in 5-minute steps) and adds the current
weather from the Buienradar JSON feed (`https://data.buienradar.nl/2.0/feed/json`),
so all data comes from one source.

- The weather comes from the nearest Buienradar weather station within 75 km.
  A value that station does not measure (temperature, wind) comes from the next
  nearest station that does. It is refreshed every 10 minutes; data older than
  60 minutes is not shown.
- Buienradar covers the Netherlands: elsewhere only the rain status is shown.
- The NL description is the Buienradar text; the EN description is derived from
  the Buienradar icon.
- Radar values below 0.1 mm/h are treated as dry.
- While the rain radar reports rain right now and the weather station still says
  clear, cloudy or fog, the icon becomes a rain cloud and the description light
  rain, rain or heavy rain (by intensity), so the text stays consistent.

You get:
- the current rain intensity (`mm/h`)
- an estimated rain total (`mm`), see below
- a status text in NL or EN, optionally with temperature, description, wind and
  a weather icon
- the temperature of the nearest weather station

Example status texts (EN, mode *Status - temperature - wind - logo*;
the parts are separated by a green dot, shown here as `●`):

- `Dry for now ● 19.7°C ● NW4 ● ☁️`
- `Raining now 1.1 mm/h ● 19.7°C ● NW4 ● ☁️`
- `Rain expected 1.1 mm/h ● 19.7°C ● NW4 ● ☁️`
- `2.2 mm/h rain expected at 14:35 ● 19.7°C ● NW4 ● ☁️`

In NL the texts are `Voorlopig droog`, `Het regent nu`, `Regen verwacht` and
`... mm/u regen verwacht om 14:35`, with a decimal comma (`19,7°C`).

## Installation

```bash
cd /home/domoticz/plugins
git clone https://github.com/MadPatrick/domoticz_weatherinfo WeatherInfo
sudo systemctl restart domoticz
```

Then go to **Setup -> Hardware** and add hardware of type **Weather Info**.

## Configuration

| Field | Description | Default |
| --- | --- | --- |
| `Latitude (lat)` | Optional latitude override. Empty = Domoticz system location. | empty |
| `Longitude (lon)` | Optional longitude override. Empty = Domoticz system location. | empty |
| `Poll-interval (min)` | How often the rain radar is fetched, in minutes. | `5` |
| `Language` | Status text language (`NL` or `EN`). | `NL` |
| `Text device` | Which parts are included in the text device. | `Status - temperature - description - wind - logo` |
| `Debug` | Extra Domoticz debug logging. | off |

`Text device` options:
- `Status - temperature`
- `Status - temperature - logo`
- `Status - temperature - wind - logo`
- `Status - temperature - description - wind - logo`

## Created devices

| Unit | Name | Type |
| --- | --- | --- |
| `1` | `Rainfall` | `Rain` |
| `2` | `Rain forecast` | `Text` |
| `3` | `Temperature` | `Temperature` |

## How the rain total works

Buienradar gives a forecast, not a measurement. At every update the plugin adds
the rain that the previous forecast predicted for the minutes that have passed
since then (at most 2 hours). The first update after a (re)start adds nothing.
So the total is an estimate based on the radar.
The plugin keeps the unrounded total, so light rain is not rounded away at each update.

The temperature device is only updated while the station data is less than an hour old;
after that Domoticz shows it as timed out (red) until new data arrives.

## Troubleshooting

### Plugin not visible
Check the plugin folder name in `/home/domoticz/plugins` and restart Domoticz.

### No data
Check internet connectivity and coordinates. The rain URL is
`https://gpsgadget.buienradar.nl/data/raintext?lat=<lat>&lon=<lon>`.
An invalid manual latitude/longitude is logged once as an error.

### Text stays "Voorlopig droog" / "Dry for now"
Usually Buienradar is not forecasting rain for that location.

## Updating

```bash
cd /home/domoticz/plugins/WeatherInfo
git pull
sudo systemctl restart domoticz
```

## Tests

The tests run without Domoticz (they use a small fake Domoticz module and fake Buienradar data):

```bash
python3 -m unittest discover tests
```
