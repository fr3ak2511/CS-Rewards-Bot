import unittest

from master_claimer import _promotion_observation_identity


class PromotionObservationIdentityTests(unittest.TestCase):
    def test_campaign_id_and_title_produce_a_stable_report_identity(self):
        first = _promotion_observation_identity({
            "campaign_id": "CAMPAIGN-101",
            "title": "Daily Snowflake",
        })
        second = _promotion_observation_identity({
            "campaign_id": "campaign-101",
            "title": "Daily Snowflake",
        })
        self.assertEqual(first, second)
        self.assertEqual(first["source"], "campaign_id")
        self.assertTrue(first["key"])

    def test_different_campaign_ids_do_not_share_identity(self):
        first = _promotion_observation_identity({
            "campaign_id": "CAMPAIGN-101",
            "title": "Daily Bonus",
        })
        second = _promotion_observation_identity({
            "campaign_id": "CAMPAIGN-205",
            "title": "Daily Bonus",
        })
        self.assertNotEqual(first["key"], second["key"])

    def test_href_is_used_when_campaign_id_is_missing(self):
        identity = _promotion_observation_identity({
            "href": "/store/promotions/daily-snowflake",
            "title": "Daily Snowflake",
        })
        self.assertEqual(identity["source"], "href")
        self.assertTrue(identity["key"])

    def test_title_only_fallback_is_not_a_report_identity(self):
        identity = _promotion_observation_identity({"title": "Daily Bonus"})
        self.assertEqual(identity, {"source": "title_only", "key": None})


if __name__ == "__main__":
    unittest.main()
