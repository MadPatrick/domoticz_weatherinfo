"""Tests for plugin.py with a fake Domoticz API and fake Buienradar data.

Run from the repository root:  python3 -m unittest discover tests
"""
import builtins
import json
import os
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import fake_domoticz  # noqa: E402

fake_domoticz.install({})
import plugin  # noqa: E402

PARAMS = {"Language": "EN", "PollInterval": "5",
          "TextDeviceFormat": "temp_desc_logo_wind", "EnableDebug": "false"}


def raintext(values, start_minute=0):
    """Buienradar raintext: one 'raw|HH:MM' line per 5 minutes."""
    return "\n".join("%03d|19:%02d" % (raw, start_minute + i * 5) for i, raw in enumerate(values))


def station(name, lat, lon, **fields):
    item = {"stationname": "Meetstation " + name, "lat": lat, "lon": lon}
    item.update(fields)
    return item


def station_feed(*stations):
    return json.dumps({"actual": {"stationmeasurements": list(stations)}})


FEED = station_feed(
    station("Schiphol", 52.30, 4.77, iconurl="https://x/a.png", weatherdescription="Helder",
            temperature=7.5, windspeedBft=4, winddirectiondegrees=300),
    station("Far away", 50.0, 6.0, temperature=1.0, windspeedBft=1, winddirectiondegrees=0),
)


class StationFeedTest(unittest.TestCase):
    def test_nearest_station(self):
        info = plugin.pick_weather_info(plugin.parse_station_feed(FEED), 52.37, 4.90, "EN")
        self.assertEqual(info["station"], "Schiphol")
        self.assertEqual(info["temperature"], 7.5)
        self.assertEqual(info["winddirection"], "NW")
        self.assertEqual(info["weatherdescription"], "Clear")

    def test_station_without_wind_direction_does_not_crash(self):
        feed = station_feed(
            station("A", 52.37, 4.90, iconurl="x/a.png", temperature=5, windspeedBft=3),
            station("B", 52.40, 4.90, temperature=6, windspeedBft=4, winddirectiondegrees=180),
        )
        info = plugin.pick_weather_info(plugin.parse_station_feed(feed), 52.37, 4.90, "NL")
        self.assertEqual(info["temperature"], 5.0)
        self.assertEqual((info["windspeed_bft"], info["winddirection"]), (4, "Z"))

    def test_no_station_in_range(self):
        self.assertIsNone(plugin.pick_weather_info(plugin.parse_station_feed(FEED), 40.0, 0.0, "EN"))

    def test_bad_feed(self):
        with self.assertRaises(ValueError):
            plugin.parse_station_feed('{"actual": {}}')

    def test_night_icon(self):
        feed = station_feed(station("A", 52.37, 4.90, iconurl="x/aa.png", weatherdescription="Helder"))
        info = plugin.pick_weather_info(plugin.parse_station_feed(feed), 52.37, 4.90, "NL")
        self.assertFalse(info["is_day"])
        self.assertEqual(plugin.resolve_weather_icon(info)[0], "moon")


class RainStatusTest(unittest.TestCase):
    def test_radar_noise_counts_as_dry(self):
        p = plugin.parse_buienradar(raintext([1, 0] + [0] * 22))
        self.assertEqual(p["mm_now"], 0.0)
        self.assertEqual(plugin.build_status_text(p, "EN"), "Dry for now")
        weather = {"icon_code": "a", "weatherdescription": "Clear"}
        self.assertIs(plugin.apply_rain_override(weather, p["mm_now"], "EN"), weather)

    def test_raining_now_units(self):
        p = plugin.parse_buienradar(raintext([120, 110] + [0] * 22))
        self.assertIn("mm/h", plugin.build_status_text(p, "EN"))
        self.assertIn("mm/u", plugin.build_status_text(p, "NL"))
        self.assertTrue(plugin.build_status_text(p, "NL").startswith("Het regent nu"))

    def test_rain_expected_at(self):
        p = plugin.parse_buienradar(raintext([0] * 6 + [100] + [0] * 17))
        self.assertIn("regen verwacht om", plugin.build_status_text(p, "NL"))
        self.assertIn("19:30", plugin.build_status_text(p, "NL"))

    def test_rain_override_on_dry_icon(self):
        weather = {"icon_code": "a", "weatherdescription": "Clear"}
        result = plugin.apply_rain_override(weather, 3.0, "EN")
        self.assertEqual(result["weatherdescription"], "Rain")
        self.assertEqual(result["icon_override"], plugin.RAIN_ICON)

    def test_rain_amount(self):
        # 2 mm/h for 30 minutes = 1 mm.
        self.assertAlmostEqual(plugin.rain_amount_for_interval([2.0] * 24, 30), 1.0)
        self.assertEqual(plugin.rain_amount_for_interval([], 30), 0.0)


class TextDeviceTest(unittest.TestCase):
    WEATHER = {"temperature": 7.5, "weatherdescription": "Clear", "icon_code": "a",
               "winddirection": "NW", "windspeed_bft": 4}

    def test_all_parts(self):
        text = plugin.append_weather_to_status("Dry for now", self.WEATHER, "temp_desc_logo_wind")
        for part in ("7,5°C", "Clear", "NW4", "&#x2600;"):
            self.assertIn(part, text)

    def test_temperature_only(self):
        text = plugin.append_weather_to_status("Dry for now", self.WEATHER, "temp")
        self.assertIn("7,5°C", text)
        self.assertNotIn("NW4", text)
        self.assertNotIn("<span title", text)

    def test_no_weather(self):
        self.assertEqual(plugin.append_weather_to_status("Dry for now", None, "temp"), "Dry for now")


class PluginFlowTest(unittest.TestCase):
    def setUp(self):
        fake_domoticz.install(dict(PARAMS))
        self.original_get = plugin.http_get_with_retry
        self.addCleanup(setattr, plugin, "http_get_with_retry", self.original_get)
        self.calls = []
        self.rain = raintext([120] * 24)
        plugin.http_get_with_retry = self.fake_get
        self.plugin = plugin.BasePlugin()
        self.addCleanup(self.plugin.onStop)

    def fake_get(self, url, timeout=10, retries=3, retry_delay=3.0, stop_event=None):
        self.calls.append(url)
        if "raintext" in url:
            return self.rain
        return FEED

    def run_fetch(self, fetch_weather=True):
        self.plugin._fetch_async(fetch_weather)
        self.plugin._fetch_thread.join(5)
        self.plugin.onHeartbeat()

    def test_start_creates_and_fills_devices(self):
        self.plugin.onStart()
        self.plugin._fetch_thread.join(5)
        self.plugin.onHeartbeat()
        self.assertEqual(sorted(builtins.Devices), [1, 2, 3])
        self.assertTrue(builtins.Devices[2].sValue.startswith("Raining now"))
        self.assertEqual(builtins.Devices[3].sValue, "7.5")
        self.assertEqual(builtins.Devices[1].sValue, "221;0.00")  # first update adds nothing

    def test_rain_total_uses_elapsed_time(self):
        self.plugin.onStart()
        self.plugin._fetch_thread.join(5)
        self.plugin.onHeartbeat()
        self.plugin._prev_rain_time -= 5 * 60  # pretend 5 minutes passed
        self.run_fetch(False)
        self.assertEqual(builtins.Devices[1].sValue, "221;0.18")

    def test_stale_weather_not_shown(self):
        self.plugin.onStart()
        self.plugin._fetch_thread.join(5)
        self.plugin.onHeartbeat()
        self.plugin._weather_time -= plugin.WEATHER_MAX_AGE + 1
        self.run_fetch(False)
        self.assertNotIn("°C", builtins.Devices[2].sValue)

    def test_only_one_fetch_at_a_time(self):
        release = threading.Event()

        def slow_get(url, **kwargs):
            release.wait(5)
            return self.rain if "raintext" in url else FEED

        plugin.http_get_with_retry = slow_get
        self.plugin.onStart()
        first = self.plugin._fetch_thread
        self.plugin._fetch_async(True)
        self.assertIs(self.plugin._fetch_thread, first)
        release.set()
        first.join(5)

    def test_unexpected_worker_error_is_logged(self):
        self.plugin.onStart()
        self.plugin._fetch_thread.join(5)
        original = plugin.parse_station_feed
        self.addCleanup(setattr, plugin, "parse_station_feed", original)
        plugin.parse_station_feed = lambda raw: 1 / 0
        self.run_fetch(True)
        self.assertTrue(any("Unexpected error" in e for e in fake_domoticz.errors()))

    def test_on_stop_interrupts_retry_wait(self):
        def waiting_get(url, timeout=10, retries=3, retry_delay=3.0, stop_event=None):
            if stop_event.wait(30):
                raise plugin.urllib.error.URLError("plugin is stopping")
            return self.rain

        plugin.http_get_with_retry = waiting_get
        self.plugin.onStart()
        thread = self.plugin._fetch_thread
        started = time.monotonic()
        self.plugin.onStop()
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(thread.is_alive())

    def test_invalid_manual_latitude(self):
        builtins.Parameters["Latitude"] = "abc"
        self.plugin.onStart()
        self.assertEqual(builtins.Devices, {})
        self.assertTrue(any("Invalid latitude" in e for e in fake_domoticz.errors()))


class LowPriorityFixesTest(unittest.TestCase):
    def test_decimal_separator_follows_language(self):
        p = plugin.parse_buienradar(raintext([120, 110] + [0] * 22))
        self.assertIn("2.2 mm/h", plugin.build_status_text(p, "EN"))
        self.assertIn("2,2 mm/u", plugin.build_status_text(p, "NL"))
        weather = {"temperature": 7.5}
        self.assertIn("7.5\u00b0C", plugin.append_weather_to_status("x", weather, "temp", "EN"))
        self.assertIn("7,5\u00b0C", plugin.append_weather_to_status("x", weather, "temp", "NL"))

    def test_no_font_tags(self):
        for values in ([120, 110] + [0] * 22, [0] * 6 + [100] + [0] * 17):
            text = plugin.build_status_text(plugin.parse_buienradar(raintext(values)), "NL")
            self.assertNotIn("<font", text)
            self.assertIn('<span style="color:yellow;">', text)

    def test_user_agent_is_sent(self):
        seen = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"ok"

        def fake_urlopen(request, timeout=10):
            seen["ua"] = request.get_header("User-agent")
            return Response()

        original = plugin.urllib.request.urlopen
        plugin.urllib.request.urlopen = fake_urlopen
        try:
            self.assertEqual(plugin.http_get_with_retry("https://example.invalid/"), "ok")
        finally:
            plugin.urllib.request.urlopen = original
        self.assertEqual(seen["ua"], plugin.USER_AGENT)

    def test_location_error_logged_once(self):
        fake_domoticz.install(dict(PARAMS, Latitude="abc"))
        p = plugin.BasePlugin()
        for _ in range(3):
            self.assertFalse(p._resolve_location())
        self.assertEqual(len([e for e in fake_domoticz.errors() if "latitude" in e]), 1)

    def test_default_poll_interval_matches_settings(self):
        fake_domoticz.install({"Language": "NL"})
        original = plugin.http_get_with_retry
        plugin.http_get_with_retry = lambda url, **kwargs: raintext([0] * 24) if "raintext" in url else FEED
        p = plugin.BasePlugin()
        try:
            p.onStart()
            p._fetch_thread.join(5)
            self.assertEqual(p._interval, 5)
        finally:
            p.onStop()
            plugin.http_get_with_retry = original


if __name__ == "__main__":
    unittest.main()
