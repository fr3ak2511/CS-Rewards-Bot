import unittest

from carousel_observation import select_authoritative_horizontal_rail


def rail(index, **overrides):
    value = {
        "index": index,
        "captured_cards": [{"id": "card"}],
        "max_scroll_left": 500,
        "is_semantic_carousel_root": False,
        "overflow_x": "hidden",
        "scroll_snap_type": "none",
        "scroll_width": 900,
    }
    value.update(overrides)
    return value


class SharedCarouselObservationTests(unittest.TestCase):
    def test_selects_unique_best_horizontal_rail_using_progression_ranking(self):
        small = rail(0, max_scroll_left=100)
        semantic = rail(1, max_scroll_left=400, is_semantic_carousel_root=True)
        selected, reason = select_authoritative_horizontal_rail([small, semantic])
        self.assertIs(selected, semantic)
        self.assertEqual(reason, "largest_observed_horizontal_rail")

    def test_rejects_equal_best_candidates_instead_of_guessing(self):
        first, second = rail(0), rail(1)
        selected, reason = select_authoritative_horizontal_rail([first, second])
        self.assertIsNone(selected)
        self.assertEqual(reason, "ambiguous_authoritative_rail")

    def test_ignores_non_card_bearing_containers(self):
        selected, reason = select_authoritative_horizontal_rail([
            {"index": 0, "captured_cards": [], "max_scroll_left": 9999},
            rail(1),
        ])
        self.assertEqual(selected["index"], 1)
        self.assertEqual(reason, "largest_observed_horizontal_rail")

    def test_empty_or_invalid_candidates_fail_closed(self):
        for value, expected in (
            (None, "no_container_candidates"),
            ([], "no_card_bearing_container"),
            ([None, "not-a-container"], "no_card_bearing_container"),
        ):
            selected, reason = select_authoritative_horizontal_rail(value)
            self.assertIsNone(selected)
            self.assertEqual(reason, expected)

    def test_custom_card_collection_key_supports_other_program_adapters(self):
        candidate = {
            "index": 3,
            "observed_tiers": [{"name": "Iron"}],
            "max_scroll_left": 200,
        }
        selected, _ = select_authoritative_horizontal_rail(
            [candidate], cards_key="observed_tiers"
        )
        self.assertIs(selected, candidate)


if __name__ == "__main__":
    unittest.main()
