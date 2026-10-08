"""Capture-time semantics (task 3.3)."""

from __future__ import annotations

import os
import time

from mdma.timepolicy import choose_capture_time, parse_exif_datetime, render_taken
from tests.helpers import BaseCase


def choose(tags=None, kind="raw", **kwargs):
    defaults = dict(
        priorities=["DateTimeOriginal", "CreateDate"],
        quicktime_utc=False,
        timezone_policy="preserve",
        source_timezone="",
        rel_path=b"x/test.ARW",
        time_overrides=[],
    )
    defaults.update(kwargs)
    return choose_capture_time(tags, kind, defaults["priorities"], defaults["quicktime_utc"],
                               defaults["timezone_policy"], defaults["source_timezone"],
                               defaults["rel_path"], defaults["time_overrides"])


class ParsingCase(BaseCase):
    def test_parse_forms(self) -> None:
        for raw in ("2026:10:07 14:23:51", "2026-10-07 14:23:51", "2026-10-07 14:23:51.5",
                    "2026-10-07 14:23:51+02:00", "2026-10-07 14:23:51Z"):
            dt, _ = parse_exif_datetime(raw)
            self.assertEqual((dt.year, dt.month, dt.day, dt.hour), (2026, 10, 7, 14), raw)

    def test_offset_preserved(self) -> None:
        _, offset = parse_exif_datetime("2026-10-07 14:23:51+02:00")
        self.assertEqual(offset, "+02:00")

    def test_z_suffix_means_utc(self) -> None:
        """Regression: Z is an explicit UTC designator, not decoration."""
        dt, offset = parse_exif_datetime("2026-10-07 14:23:51Z")
        self.assertEqual(offset, "+00:00")
        self.assertEqual(dt.utcoffset().total_seconds(), 0)

    def test_companion_offset_tag_combines(self) -> None:
        """Regression: OffsetTimeOriginal must enrich a naive value."""
        choice, _ = choose(
            {"DateTimeOriginal": "2026-10-07 14:23:51", "OffsetTimeOriginal": "+02:00"}
        )
        self.assertEqual(choice.offset, "+02:00")
        self.assertEqual(choice.certainty, "exact")

    def test_companion_subsecond_combines(self) -> None:
        """Regression: SubSecTimeOriginal must enrich a whole-second value."""
        choice, _ = choose(
            {"DateTimeOriginal": "2026-10-07 14:23:51", "SubSecTimeOriginal": "52"}
        )
        self.assertEqual(choice.value_iso, "2026-10-07 14:23:51.520000")

    def test_video_create_date_has_quicktime_uncertainty(self) -> None:
        """Regression: CreateDate in video containers is a QuickTime tag."""
        choice, _ = choose({"CreateDate": "2026-03-03 10:00:00"}, kind="video",
                           priorities=["CreateDate"])
        self.assertEqual(choice.uncertainty, "quicktime-offset-unknown")
        self.assertEqual(choice.certainty, "uncertain")

    def test_still_create_date_keeps_wall_time_without_quicktime_flag(self) -> None:
        choice, _ = choose({"CreateDate": "2026-03-03 10:00:00"}, kind="still",
                           priorities=["CreateDate"])
        self.assertIsNone(choice.uncertainty)
        self.assertEqual(choice.certainty, "wall")

    def test_impossible_times_rejected(self) -> None:
        for raw in ("2026-13-07 14:23:51", "2026-10-32 14:23:51", "2026-10-07 25:23:51",
                    "yesterday"):
            with self.assertRaises(ValueError):
                parse_exif_datetime(raw)


class SelectionCase(BaseCase):
    def test_photo_priority_datetimeoriginal_first(self) -> None:
        choice, warning = choose(
            {"DateTimeOriginal": "2026-01-01 10:00:00", "CreateDate": "2026-02-02 10:00:00"}
        )
        self.assertIsNone(warning)
        self.assertEqual(choice.tag, "DateTimeOriginal")
        self.assertEqual(choice.certainty, "wall")

    def test_create_date_fallback(self) -> None:
        choice, _ = choose({"CreateDate": "2026-02-02 10:00:00+01:00"})
        self.assertEqual(choice.tag, "CreateDate")
        self.assertEqual(choice.offset, "+01:00")
        self.assertEqual(choice.certainty, "exact")

    def test_missing_dates_give_none(self) -> None:
        choice, warning = choose({})
        self.assertIsNone(choice)
        self.assertIsNone(warning)

    def test_broken_date_reported_not_silent(self) -> None:
        choice, warning = choose({"DateTimeOriginal": "2026-13-99 99:99:99"})
        self.assertIsNone(choice)
        self.assertIsNotNone(warning)

    def test_broken_date_does_not_exclude_media(self) -> None:
        # The media remains selected by the registry; the choice is None so
        # planning places it under _undated (verified in end-to-end tests).
        choice, _ = choose({"DateTimeOriginal": "garbage"}, time_overrides=[])
        self.assertIsNone(choice)

    def test_quicktime_wall_time_with_uncertainty(self) -> None:
        choice, _ = choose({"MediaCreateDate": "2026-03-03 10:00:00"}, kind="video",
                           priorities=["MediaCreateDate"])
        self.assertEqual(choice.certainty, "uncertain")
        self.assertEqual(choice.uncertainty, "quicktime-offset-unknown")
        self.assertIsNone(choice.offset)

    def test_quicktime_utc_policy(self) -> None:
        choice, _ = choose({"MediaCreateDate": "2026-03-03 10:00:00"}, kind="video",
                           priorities=["MediaCreateDate"], quicktime_utc=True)
        self.assertEqual(choice.certainty, "exact")
        self.assertEqual(choice.offset, "+00:00")

    def test_explicit_offset_beats_quicktime_uncertainty(self) -> None:
        choice, _ = choose({"CreationDate": "2026-03-03 10:00:00+02:00"}, kind="video",
                           priorities=["CreationDate"])
        self.assertEqual(choice.certainty, "exact")
        self.assertIsNone(choice.uncertainty)

    def test_convert_requires_resolvable_time(self) -> None:
        choice, _ = choose({"DateTimeOriginal": "2026-10-07 14:23:51"},
                           timezone_policy="convert", source_timezone="Europe/Berlin")
        self.assertEqual(choice.certainty, "exact")
        self.assertEqual(choice.offset, "+02:00")

    def test_dst_fold_is_undated_not_guessed(self) -> None:
        # 2026-10-25 02:30 happens twice in Europe/Berlin (CEST->CET fold).
        choice, warning = choose({"DateTimeOriginal": "2026-10-25 02:30:00"},
                                 timezone_policy="convert", source_timezone="Europe/Berlin")
        self.assertIsNone(choice)
        self.assertIn("ambiguous", warning)

    def test_spring_forward_gap_is_undated(self) -> None:
        # 2026-03-29 02:30 does not exist in Europe/Berlin.
        choice, warning = choose({"DateTimeOriginal": "2026-03-29 02:30:00"},
                                 timezone_policy="convert", source_timezone="Europe/Berlin")
        self.assertIsNone(choice)
        self.assertIn("nonexistent", warning)

    def test_override_applies_when_metadata_missing(self) -> None:
        overrides = [{"match": r"DJI_\d+\.MP4", "taken": "2026-08-01 10:00:00",
                      "offset": "+02:00"}]
        choice, _ = choose(None, kind="video", priorities=["MediaCreateDate"],
                           rel_path=b"x/DJI_0001.MP4", time_overrides=overrides)
        self.assertEqual(choice.tag, "override")
        self.assertEqual(choice.offset, "+02:00")

    def test_file_modify_date_is_never_used(self) -> None:
        choice, _ = choose({"FileModifyDate": "2020-01-01 00:00:00"})
        self.assertIsNone(choice)


class HostTimezoneCase(BaseCase):
    def test_identical_plans_under_different_host_timezones(self) -> None:
        tags = {"DateTimeOriginal": "2026-10-07 14:23:51"}
        results = []
        for tz in ("UTC", "America/New_York"):
            old = os.environ.get("TZ")
            os.environ["TZ"] = tz
            time.tzset()
            try:
                choice, _ = choose(tags)
                results.append((choice.value_iso, choice.offset, render_taken(choice)))
            finally:
                if old is None:
                    os.environ.pop("TZ", None)
                else:
                    os.environ["TZ"] = old
                time.tzset()
        self.assertEqual(results[0], results[1])
