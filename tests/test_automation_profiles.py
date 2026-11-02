"""Automatic source selection must remain explicit and unambiguous."""
from types import SimpleNamespace

from mdma.config import ConfigError, load_automation_profiles, load_configured_device_profiles, matching_automation_profile
from tests.helpers import BaseCase


class AutomationProfilesCase(BaseCase):
    def test_manual_profile_does_not_enable_automatic_import(self):
        self.write_config("[profiles.a.target]\nroot='/archive'\n"
                          "[profiles.a.device]\nfilesystem_uuid='ABCD'\nauto_unmount=true\n")
        path = self.path('config.toml')
        self.assertEqual(load_automation_profiles(path), [])
        profiles = load_configured_device_profiles(path)
        self.assertEqual(len(profiles), 1)
        self.assertTrue(profiles[0].matches(SimpleNamespace(uuid='ABCD', reader_serial='r')))
        self.assertTrue(profiles[0].auto_unmount)

    def test_disabled_and_unknown_sources_do_not_match(self):
        self.write_config("[profiles.a.target]\nroot='/archive'\n"
                          "[profiles.a.device]\nfilesystem_uuid='ABCD'\n")
        profiles = load_automation_profiles(self.path("config.toml"))
        self.assertEqual(profiles, [])
        self.assertIsNone(matching_automation_profile(SimpleNamespace(uuid='ABCD', reader_serial='r'), profiles))

    def test_reader_restriction_and_ambiguity(self):
        self.write_config("[global.target]\nroot='/archive'\n"
                          "[profiles.a.device]\nauto_import=true\nfilesystem_uuid='ABCD'\nreader_serial='r'\n"
                          "[profiles.b.device]\nauto_import=true\nfilesystem_uuid='ABCD'\nreader_serial='s'\n")
        profiles = load_automation_profiles(self.path("config.toml"))
        device = SimpleNamespace(uuid='ABCD', reader_serial='r')
        self.assertEqual(matching_automation_profile(device, profiles).name, 'a')
        self.assertFalse(profiles[0].auto_unmount)
        self.assertIsNone(matching_automation_profile(SimpleNamespace(uuid='', reader_serial='r'), profiles))
        self.write_config("[global.target]\nroot='/archive'\n"
                          "[profiles.a.device]\nauto_import=true\nfilesystem_uuid='ABCD'\n"
                          "[profiles.b.device]\nauto_import=true\nfilesystem_uuid='ABCD'\nreader_serial='r'\n")
        with self.assertRaisesRegex(ConfigError, 'ambiguous'):
            matching_automation_profile(device, load_automation_profiles(self.path('config.toml')))

    def test_enabled_profile_requires_own_uuid(self):
        self.write_config("[global.target]\nroot='/archive'\n"
                          "[global.device]\nfilesystem_uuid='ABCD'\n"
                          "[profiles.a.device]\nauto_import=true\n")
        with self.assertRaisesRegex(ConfigError, 'filesystem_uuid'):
            load_automation_profiles(self.path('config.toml'))
