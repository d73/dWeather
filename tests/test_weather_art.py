import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from dweather.models import DailyItem
from dweather.weather_art import (
    CONDITION_LAYERS,
    CONDITION_NAMES,
    LayerPlan,
    city_is_day,
    compose_background,
    plan_layers,
)

try:
    from PIL import Image
except ImportError:
    Image = None


class LayerPlanTests(unittest.TestCase):
    def test_local_daylight_and_missing_sun_times(self):
        days = [DailyItem(date="2026-06-01", sunrise="06:00:00", sunset="18:00:00")]
        with patch("dweather.weather_art.ZoneInfo", return_value=UTC):
            self.assertTrue(city_is_day("UTC", days, now=datetime(2026, 6, 1, 12, tzinfo=UTC)))
            self.assertFalse(city_is_day("UTC", days, now=datetime(2026, 6, 1, 23, tzinfo=UTC)))
            self.assertIsNone(city_is_day("UTC", [], now=datetime(2026, 6, 1, 12, tzinfo=UTC)))

    def test_sun_epochs_work_without_timezone_database(self):
        days = [DailyItem(date="2026-06-01", sunrise_epoch=1780293600, sunset_epoch=1780336800)]
        self.assertTrue(city_is_day(None, days, now=datetime.fromtimestamp(1780315200, UTC)))
        self.assertFalse(city_is_day(None, days, now=datetime.fromtimestamp(1780340400, UTC)))
        self.assertIsNone(city_is_day(None, days, now=datetime.fromtimestamp(1780600000, UTC)))

    def test_timezone_fallback_uses_city_local_time_and_dst(self):
        days = [DailyItem(date="2026-06-01", sunrise="06:00:00", sunset="20:00:00")]
        self.assertTrue(city_is_day("America/Los_Angeles", days, now=datetime(2026, 6, 2, 2, tzinfo=UTC)))
        self.assertFalse(city_is_day("America/Los_Angeles", days, now=datetime(2026, 6, 2, 5, tzinfo=UTC)))

    def test_all_provider_ids_and_english_names_are_mapped(self):
        self.assertEqual(set(CONDITION_LAYERS), set(range(1, 44)))
        self.assertEqual(len(CONDITION_NAMES), 43)
        for number, name in enumerate(CONDITION_NAMES, 1):
            by_id = plan_layers(f"type_{number}", None, is_day=True)
            by_name = plan_layers(name, None, is_day=True)
            self.assertEqual(
                (by_id.sky, by_id.overlays, len(by_id.approximations)),
                (by_name.sky, by_name.overlays, len(by_name.approximations)),
            )

    def test_multiple_conditions_are_combined_in_draw_order(self):
        plan = plan_layers("Rain, Partially cloudy", "rain", is_day=True)
        self.assertEqual(plan.sky, "sky-overcast-day")
        self.assertEqual(plan.overlays, ("clouds-heavy", "rain"))
        self.assertEqual(plan_layers("Rain, Snow", "rain", is_day=False).overlays, ("clouds-heavy", "rain", "snow"))

    def test_night_and_expanded_icons(self):
        self.assertEqual(plan_layers("Clear", "clear-night").overlays, ("moon-stars",))
        plan = plan_layers(None, "thunder-showers-night")
        self.assertEqual(plan.sky, "sky-storm")
        self.assertEqual(plan.overlays, ("clouds-heavy", "rain", "lightning"))
        mixed = plan_layers(None, "rain-snow-showers-night")
        self.assertEqual(mixed.overlays, ("clouds-heavy", "rain", "snow"))
        self.assertFalse(mixed.unknown)

    def test_unknown_and_missing_values_do_not_claim_sunshine(self):
        plan = plan_layers("new condition", "new-icon")
        self.assertEqual(plan.sky, "sky-overcast-day")
        self.assertEqual(plan.unknown, ("new condition", "icon:new-icon"))
        self.assertIn("day/night unavailable", plan.approximations)
        self.assertNotIn("sun", plan.overlays)

    def test_nearby_precipitation_does_not_imply_local_rain(self):
        plan = plan_layers("Precipitation In Vicinity", "clear-day")
        self.assertNotIn("rain", plan.overlays)
        self.assertIn("Precipitation In Vicinity", plan.approximations)

    def test_sky_trend_alone_does_not_claim_clear_weather(self):
        plan = plan_layers("Sky Coverage Increasing", None, is_day=True)
        self.assertEqual(plan.sky, "sky-overcast-day")
        self.assertNotIn("sun", plan.overlays)
        self.assertIn("sky cover unavailable", plan.approximations)


@unittest.skipIf(Image is None, "Pillow is needed for image compositing")
class CompositeTests(unittest.TestCase):
    def test_actual_artwork_covers_all_conditions_and_crops(self):
        assets = Path(__file__).resolve().parents[1] / "dweather" / "web" / "weather-art"
        for condition in CONDITION_NAMES:
            for is_day in (True, False):
                plan = plan_layers(condition, None, is_day=is_day)
                for size in ((620, 300), (300, 300)):
                    with self.subTest(condition=condition, is_day=is_day, size=size):
                        image = compose_background(plan, assets, size=size)
                        self.assertEqual(image.size, size)
                        self.assertEqual(image.getchannel("A").getextrema(), (255, 255))

    def test_alpha_overlay_and_square_crop(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (620, 300), (200, 0, 0, 255)).save(root / "sky-clear-day.png")
            Image.new("RGBA", (620, 300), (0, 0, 200, 128)).save(root / "sun.png")
            result = compose_background(LayerPlan("sky-clear-day", ("sun",)), root, size=(300, 300))
            self.assertEqual(result.size, (300, 300))
            self.assertEqual(result.getpixel((100, 100)), (100, 0, 100, 255))

    def test_rejects_invalid_or_misaligned_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            Image.new("RGBA", (620, 300), (0, 0, 0, 255)).save(root / "sky-clear-day.png")
            Image.new("RGBA", (2, 2), (0, 0, 0, 0)).save(root / "sun.png")
            with self.assertRaisesRegex(ValueError, "620×300"):
                compose_background(LayerPlan("sky-clear-day", ("sun",)), root)
            with self.assertRaisesRegex(ValueError, "Unknown artwork"):
                compose_background(LayerPlan("../unexpected", ()), root)


if __name__ == "__main__":
    unittest.main()
