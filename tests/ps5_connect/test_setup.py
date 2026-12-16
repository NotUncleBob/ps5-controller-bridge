"""Offline tests for PS5 Connect setup selection validation."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import MagicMock


SOURCE = Path(__file__).resolve().parents[2] / "custom_components" / "ps5_connect" / "setup.py"
spec = importlib.util.spec_from_file_location("ps5_connect_setup_test", SOURCE)
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class SetupTests(unittest.TestCase):
    def test_external_switch_inventory_excludes_ps5_connect_entities(self):
        entities = [
            type("Entity", (), {"entity_id": "switch.other_plug", "platform": "shelly"})(),
            type("Entity", (), {"entity_id": "switch.ps5_connect_power", "platform": "ps5_connect"})(),
            type("Entity", (), {"entity_id": "sensor.ps5_connect", "platform": "ps5_connect"})(),
        ]
        self.assertEqual(setup.external_switch_ids(entities), ["switch.other_plug"])

    def test_usb_hotplug_uses_product_ids_and_ignores_other_devices(self):
        def device(vendor, product):
            node = MagicMock()
            node.name = "1-2"
            node.__truediv__.side_effect = lambda key: MagicMock(
                read_text=MagicMock(return_value={"idVendor": vendor, "idProduct": product}[key]))
            return node

        root = MagicMock()
        hub = device("1d6b", "0002")
        root.iterdir.return_value = [hub, device("1234", "09cc")]
        self.assertEqual(setup.controller_usb_status(root), {"available": True, "models": []})
        root.iterdir.return_value = [hub, device("054C", "09CC"), device("054c", "05c4"),
                                     device("054c", "0ce6")]
        self.assertEqual(setup.controller_usb_status(root)["models"],
                         ["dualsense", "dualshock4", "dualshock4"])
        root.iterdir.side_effect = PermissionError()
        self.assertFalse(setup.controller_usb_status(root)["available"])

    def setUp(self):
        self.users = [{
            "uid": 7, "name": "Player", "slot": 2, "activated": True,
            "account_id_b64": "AQIDBAUGBwg=",
        }]
        self.titles = [{
            "title_id": "PPSA00001", "title_name": "Installed",
            "system": False,
        }]

    def test_accepts_verified_profile_catalog_title_and_current_switch(self):
        selected = setup.validate_setup(
            7, "PPSA00001", "switch.ps5_plug", self.users, self.titles,
            lambda entity_id: entity_id == "switch.ps5_plug",
        )
        self.assertEqual(selected, {
            "uid": 7, "title_id": "PPSA00001",
            "switch_entity_id": "switch.ps5_plug",
        })
        self.assertEqual(
            setup.setup_status({
                "setup_has_jailbreak": True,
                "setup_controller_type": "dualsense",
                "setup_uid": 7, "setup_title_id": "PPSA00001",
                "setup_switch_entity_id": "switch.ps5_plug",
                "show_panel": True,
            }),
            {**selected, "has_jailbreak": True, "controller_type": "dualsense",
             "switch_configured": True, "controller_name": None,
             "controller_verified": False, "title_name_saved": False},
        )

    def test_panel_requires_saved_pairing_and_choices_but_not_a_separate_session(self):
        options = {"setup_has_jailbreak": True, "setup_controller_type": "dualshock4",
                   "setup_bt_controller": "ds4", "setup_bt_verified": True,
                   "setup_rp_profile": "user_7",
                   "setup_uid": 7, "setup_title_id": "PPSA00001",
                   "setup_title_name": "Installed", "setup_switch_entity_id": ""}
        self.assertTrue(setup.panel_ready(options, paired=True, library=None))
        self.assertFalse(setup.panel_ready(options, paired=False, library=None))
        for field in options:
            partial = options.copy()
            del partial[field]
            with self.subTest(field=field):
                self.assertFalse(setup.panel_ready(partial, paired=True, library={"titles": self.titles}))
        self.assertFalse(setup.panel_ready(dict(options, setup_uid=8), paired=True, library=None))
        self.assertFalse(setup.panel_ready({}, paired=True, library=None))

    def test_usb_pad_alone_cannot_complete_setup_without_verified_bluetooth(self):
        options = {"setup_controller_type": "dualshock4", "setup_usb_controller": "ds4-usb",
                   "setup_has_jailbreak": True, "setup_rp_profile": "user_7",
                   "setup_uid": 7, "setup_title_id": "PPSA00001", "setup_title_name": "Installed"}
        self.assertFalse(setup.panel_ready(options, paired=True, library=None))
        options["setup_switch_entity_id"] = ""
        self.assertFalse(setup.panel_ready(options, paired=True, library=None))
        self.assertFalse(setup.setup_status(options)["controller_verified"])
        for invalid in (None, "", "../pad", False):
            self.assertFalse(setup.panel_ready(dict(options, setup_bt_controller=invalid,
                                                     setup_bt_verified=True),
                                               paired=True, library=None))
        self.assertFalse(setup.panel_ready(dict(options, setup_bt_controller="ds4-bt",
                                                 setup_bt_verified=False),
                                           paired=True, library=None))
        self.assertTrue(setup.panel_ready(dict(options, setup_bt_controller="ds4-bt",
                                                setup_bt_verified=True),
                                          paired=True, library=None))
        self.assertFalse(setup.panel_ready(dict(options, setup_controller_type="dualsense"),
                                           paired=True, library=None))

    def test_panel_without_jailbreak_waits_for_completed_remote_play_scan(self):
        options = {"setup_has_jailbreak": False, "setup_controller_type": "none",
                   "setup_rp_profile": "player",
                   "setup_switch_entity_id": ""}
        for library in (None, {"source": "remote_play", "incomplete": True},
                        {"source": "ava1", "incomplete": False}):
            self.assertFalse(setup.panel_ready(options, paired=False, library=library))
        self.assertFalse(setup.panel_ready(options, paired=False,
                                          library={"source": "remote_play", "incomplete": False}))
        self.assertFalse(setup.panel_ready(
            dict(options, setup_bt_controller="ds4-bt", setup_bt_verified=True), paired=False,
            library={"source": "remote_play", "incomplete": False}))
        options.update(setup_controller_type="dualsense", setup_bt_controller="dual",
                       setup_bt_verified=True)
        self.assertTrue(setup.panel_ready(options, paired=False,
                                         library={"source": "remote_play", "incomplete": False}))

    def test_equipment_requires_explicit_mode_and_controller(self):
        self.assertEqual(setup.validate_equipment(True, "dualsense"),
                         {"has_jailbreak": True, "controller_type": "dualsense"})
        for mode, controller in ((None, "dualsense"), ("yes", "dualsense"),
                                 (False, "unknown"), (True, "none")):
            with self.subTest(mode=mode, controller=controller):
                with self.assertRaises(ValueError):
                    setup.validate_equipment(mode, controller)

    def test_switch_choice_can_be_saved_without_console_catalog(self):
        exists = lambda entity_id: entity_id == "switch.ps5_plug"
        self.assertEqual(setup.validate_switch_choice("switch.ps5_plug", exists),
                         "switch.ps5_plug")
        self.assertEqual(setup.validate_switch_choice("", exists), "")
        for invalid in ("light.ps5_plug", "switch.missing", None):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    setup.validate_switch_choice(invalid, exists)

    def test_refuses_ambiguous_or_unactivated_profile(self):
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            setup.validate_setup(
                7, "PPSA00001", "", self.users * 2, self.titles,
                lambda _: True,
            )
        for unusable in (
            {**self.users[0], "slot": None},
            {**self.users[0], "activated": False},
            {**self.users[0], "account_id_b64": None},
        ):
            with self.subTest(unusable=unusable):
                with self.assertRaisesRegex(ValueError, "verified"):
                    setup.validate_setup(
                        7, "PPSA00001", "", [unusable], self.titles,
                        lambda _: True,
                    )

    def test_partial_catalog_cannot_validate_a_retained_title(self):
        complete = {
            "titles": self.titles,
            "incomplete": False,
            "registered_unavailable": False,
        }
        self.assertIs(setup.verified_catalog_titles(complete), self.titles)
        for partial in (
            {**complete, "incomplete": True},
            {**complete, "registered_unavailable": True},
            {**complete, "incomplete": None},
        ):
            with self.subTest(partial=partial):
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    setup.verified_catalog_titles(partial)

    def test_application_selection_requires_one_regular_catalog_title(self):
        self.assertEqual(setup.validate_title_choice("PPSA00001", self.titles),
                         "PPSA00001")
        for title_id, titles in (
            ("PSUP00001", [{"title_id": "PSUP00001", "system": False}]),
            ("PPSA00001", self.titles * 2),
            ("PPSA00001", [{**self.titles[0], "system": True}]),
            ("MISSING", self.titles),
        ):
            with self.subTest(title_id=title_id, titles=titles):
                with self.assertRaises(ValueError):
                    setup.validate_title_choice(title_id, titles)

    def test_application_requires_a_saved_profile_that_is_still_ready(self):
        self.assertEqual(setup.validate_user_choice(7, self.users), 7)
        for users in ([], self.users * 2, [{**self.users[0], "activated": False}]):
            with self.subTest(users=users):
                with self.assertRaises(ValueError):
                    setup.validate_user_choice(7, users)

    def test_refuses_system_or_ambiguous_title_and_stale_switch(self):
        for titles in (
            [{**self.titles[0], "system": True}],
            self.titles * 2,
        ):
            with self.subTest(titles=titles):
                with self.assertRaisesRegex(ValueError, "unambiguous"):
                    setup.validate_setup(
                        7, "PPSA00001", "", self.users, titles,
                        lambda _: True,
                    )
        with self.assertRaisesRegex(ValueError, "unavailable"):
            setup.validate_setup(
                7, "PPSA00001", "switch.missing", self.users, self.titles,
                lambda _: False,
            )


if __name__ == "__main__":
    unittest.main()
