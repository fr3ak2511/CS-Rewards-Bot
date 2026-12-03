import copy
import unittest

from progression_api_evidence import build_progression_api_evidence_summary


THRESHOLDS = [
    3, 6, 12, 15, 18, 56, 59, 62, 65, 123, 126, 129, 141,
    147, 186, 189, 192, 195, 400, 600, 680, 750, 880, 950, 1000,
]


def make_payload():
    tiers = []
    for index, threshold in enumerate(THRESHOLDS):
        item_id = f"item-{index}"
        tiers.append({
            "value": threshold,
            "is_claimed": index < 2,
            "claim_enabled": False,
            "items": [{"item_id": item_id, "quantity": index + 1, "sku": None}],
            "items_read": [{
                "id": item_id,
                "name": f"Reward {index + 1}",
                "sku": f"SKU-{index + 1}",
                "quantity": index + 1,
                "type": "currency",
            }],
        })
    return {
        "id": "sample-progression-program",
        "name": "Sample Reward Chain",
        "balance": 9,
        "tiers_read": tiers,
        "ignored_private_or_unneeded_field": "must not be copied",
    }


class ProgressionApiEvidenceTests(unittest.TestCase):
    def test_full_25_tier_inventory_matches_independent_ui_thresholds(self):
        summary = build_progression_api_evidence_summary(
            make_payload(), expected_ui_thresholds=THRESHOLDS,
        )
        self.assertTrue(summary["schema_valid"])
        self.assertTrue(summary["inventory_matches_independently_observed_ui"])
        self.assertTrue(summary["inventory_completeness_established"])
        self.assertEqual(summary["tier_count"], 25)
        self.assertEqual(summary["thresholds"], THRESHOLDS)
        self.assertEqual(summary["claimed_tier_count"], 2)
        self.assertEqual(summary["not_claimed_tier_count"], 23)
        self.assertEqual(summary["unknown_claim_status_tier_count"], 0)
        self.assertTrue(summary["portal_claim_status_complete"])

    def test_claim_enabled_is_not_used_as_a_proxy_for_is_claimed(self):
        summary = build_progression_api_evidence_summary(
            make_payload(), expected_ui_thresholds=THRESHOLDS,
        )
        first, third = summary["tiers"][0], summary["tiers"][2]
        self.assertTrue(first["is_claimed"])
        self.assertEqual(first["portal_claim_state"], "claimed")
        self.assertFalse(first["claim_enabled"])
        self.assertFalse(third["is_claimed"])
        self.assertEqual(third["portal_claim_state"], "not_claimed")
        self.assertFalse(third["claim_enabled"])

    def test_unclaimed_tier_is_not_promoted_to_claimable_locked_or_pending(self):
        summary = build_progression_api_evidence_summary(
            make_payload(), expected_ui_thresholds=THRESHOLDS,
        )
        tier = summary["tiers"][2]
        self.assertEqual(tier["portal_claim_state"], "not_claimed")
        self.assertNotIn("classification", tier)
        self.assertNotIn("pending", tier["portal_claim_state"])

    def test_reward_metadata_preserves_multiple_items_and_both_quantities(self):
        payload = make_payload()
        payload["tiers_read"][0]["items"].append({
            "item_id": "item-bonus", "quantity": None, "sku": None,
        })
        payload["tiers_read"][0]["items_read"].append({
            "id": "item-bonus", "name": "Bonus Reward", "sku": "BONUS",
            "quantity": 1, "type": "item",
        })
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        rewards = summary["tiers"][0]["rewards"]
        self.assertEqual(len(rewards), 2)
        self.assertIsNone(rewards[1]["configured_quantity"])
        self.assertEqual(rewards[1]["resolved_quantity"], 1)
        self.assertEqual(rewards[1]["resolved_name"], "Bonus Reward")

    def test_threshold_mismatch_does_not_establish_inventory_completeness(self):
        expected = THRESHOLDS[:-1]
        summary = build_progression_api_evidence_summary(
            make_payload(), expected_ui_thresholds=expected,
        )
        self.assertFalse(summary["inventory_matches_independently_observed_ui"])
        self.assertFalse(summary["inventory_completeness_established"])

    def test_inventory_completeness_is_not_claimed_without_ui_cross_check(self):
        summary = build_progression_api_evidence_summary(make_payload())
        self.assertFalse(summary["inventory_completeness_established"])
        self.assertIn("expected_ui_thresholds_missing_or_invalid", summary["inventory_errors"])

    def test_duplicate_or_unsorted_thresholds_fail_closed(self):
        payload = make_payload()
        payload["tiers_read"][1]["value"] = payload["tiers_read"][0]["value"]
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        self.assertFalse(summary["inventory_completeness_established"])
        self.assertIn("duplicate_tier_threshold:3", summary["inventory_errors"])

        payload = make_payload()
        payload["tiers_read"][0], payload["tiers_read"][1] = (
            payload["tiers_read"][1], payload["tiers_read"][0]
        )
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        self.assertFalse(summary["inventory_completeness_established"])
        self.assertIn("tier_thresholds_not_sorted", summary["inventory_errors"])

    def test_missing_or_non_boolean_claim_status_stays_unknown(self):
        payload = make_payload()
        del payload["tiers_read"][2]["is_claimed"]
        payload["tiers_read"][3]["is_claimed"] = "false"
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        self.assertFalse(summary["portal_claim_status_complete"])
        self.assertEqual(summary["tiers"][2]["portal_claim_state"], "unknown")
        self.assertEqual(summary["tiers"][3]["portal_claim_state"], "unknown")
        self.assertEqual(summary["unknown_claim_status_tier_count"], 2)

    def test_non_boolean_claim_enabled_is_preserved_as_missing_not_inferred(self):
        payload = make_payload()
        payload["tiers_read"][0]["claim_enabled"] = "false"
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        self.assertIsNone(summary["tiers"][0]["claim_enabled"])
        self.assertTrue(summary["tiers"][0]["is_claimed"])
        self.assertIn("tier_claim_enabled_not_boolean:3", summary["inventory_errors"])

    def test_reward_details_match_by_id_when_items_read_are_reordered(self):
        payload = make_payload()
        tier = payload["tiers_read"][0]
        tier["items"].append({"item_id": "item-bonus", "quantity": 7, "sku": None})
        tier["items_read"].append({
            "id": "item-bonus", "name": "Bonus Reward", "sku": "BONUS",
            "quantity": 70, "type": "item",
        })
        tier["items_read"].reverse()

        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        rewards = summary["tiers"][0]["rewards"]
        by_id = {reward["item_id"]: reward for reward in rewards}
        self.assertEqual(by_id["item-0"]["resolved_name"], "Reward 1")
        self.assertEqual(by_id["item-0"]["resolved_quantity"], 1)
        self.assertEqual(by_id["item-bonus"]["resolved_name"], "Bonus Reward")
        self.assertEqual(by_id["item-bonus"]["resolved_quantity"], 70)
        self.assertFalse(summary["metadata_errors"])

    def test_missing_resolved_id_does_not_fall_back_to_array_position(self):
        payload = make_payload()
        del payload["tiers_read"][0]["items_read"][0]["id"]
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        reward = summary["tiers"][0]["rewards"][0]
        self.assertEqual(reward["item_id"], "item-0")
        self.assertIsNone(reward["resolved_name"])
        self.assertIsNone(reward["resolved_quantity"])
        self.assertIn("reward_item_resolved_id_missing:3:0", summary["metadata_errors"])
        self.assertIn("reward_item_detail_missing:3:item-0", summary["metadata_errors"])
        self.assertFalse(summary["schema_valid"])

    def test_duplicate_resolved_ids_are_ambiguous_and_not_positionally_paired(self):
        payload = make_payload()
        payload["tiers_read"][0]["items"].append({
            "item_id": "item-bonus", "quantity": 2, "sku": None,
        })
        payload["tiers_read"][0]["items_read"].append({
            "id": "item-0", "name": "Wrong duplicate", "sku": "DUP",
            "quantity": 999, "type": "item",
        })
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        rewards = {reward["item_id"]: reward for reward in summary["tiers"][0]["rewards"]}
        self.assertIsNone(rewards["item-0"]["resolved_name"])
        self.assertIsNone(rewards["item-0"]["resolved_quantity"])
        self.assertIn(
            "reward_item_resolved_id_duplicate:3:item-0",
            summary["metadata_errors"],
        )
        self.assertIn(
            "reward_item_detail_ambiguous:3:item-0",
            summary["metadata_errors"],
        )
        self.assertFalse(summary["schema_valid"])

    def test_duplicate_configured_ids_do_not_attach_the_same_resolved_reward_twice(self):
        payload = make_payload()
        payload["tiers_read"][0]["items"].append({
            "item_id": "item-0", "quantity": 99, "sku": None,
        })
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        rewards = summary["tiers"][0]["rewards"]
        self.assertEqual(len(rewards), 2)
        self.assertTrue(all(reward["resolved_name"] is None for reward in rewards))
        self.assertTrue(all(reward["resolved_quantity"] is None for reward in rewards))
        self.assertIn(
            "reward_item_configured_id_duplicate:3:item-0",
            summary["metadata_errors"],
        )
        self.assertIn(
            "reward_item_configured_id_ambiguous:3:item-0",
            summary["metadata_errors"],
        )
        self.assertFalse(summary["schema_valid"])

    def test_meaningful_identifier_whitespace_is_preserved_and_not_cross_matched(self):
        payload = make_payload()
        tier = payload["tiers_read"][0]
        tier["items"][0]["item_id"] = "item-0 "
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        reward = summary["tiers"][0]["rewards"][0]
        self.assertEqual(reward["item_id"], "item-0 ")
        self.assertIsNone(reward["resolved_name"])
        self.assertIn("reward_item_detail_missing:3:item-0 ", summary["metadata_errors"])
        self.assertIn("reward_item_resolved_id_unmatched:3:item-0", summary["metadata_errors"])
        self.assertFalse(summary["schema_valid"])

    def test_identifiers_longer_than_label_limit_do_not_collide(self):
        payload = make_payload()
        prefix = "x" * 120
        configured_id = prefix + "-configured"
        resolved_id = prefix + "-resolved"
        tier = payload["tiers_read"][0]
        tier["items"][0]["item_id"] = configured_id
        tier["items_read"][0]["id"] = resolved_id
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        reward = summary["tiers"][0]["rewards"][0]
        self.assertEqual(reward["item_id"], configured_id)
        self.assertIsNone(reward["resolved_name"])
        self.assertIn(
            f"reward_item_detail_missing:3:{configured_id}",
            summary["metadata_errors"],
        )
        self.assertIn(
            f"reward_item_resolved_id_unmatched:3:{resolved_id}",
            summary["metadata_errors"],
        )
        self.assertFalse(summary["schema_valid"])

    def test_exact_opaque_identifiers_still_match(self):
        payload = make_payload()
        exact_id = "opaque  identifier with  meaningful spacing"
        payload["tiers_read"][0]["items"][0]["item_id"] = exact_id
        payload["tiers_read"][0]["items_read"][0]["id"] = exact_id
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        reward = summary["tiers"][0]["rewards"][0]
        self.assertEqual(reward["item_id"], exact_id)
        self.assertEqual(reward["resolved_name"], "Reward 1")
        self.assertFalse(summary["metadata_errors"])

    def test_invalid_configured_reward_record_is_reported_without_crashing(self):
        payload = make_payload()
        payload["tiers_read"][0]["items"].append("not-an-item-object")
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        self.assertIn(
            "reward_item_record_invalid:3:1",
            summary["metadata_errors"],
        )
        self.assertFalse(summary["schema_valid"])

    def test_unmatched_resolved_item_is_reported(self):
        payload = make_payload()
        payload["tiers_read"][0]["items_read"][0]["id"] = "unconfigured-item"
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        reward = summary["tiers"][0]["rewards"][0]
        self.assertIsNone(reward["resolved_name"])
        self.assertIn(
            "reward_item_resolved_id_unmatched:3:unconfigured-item",
            summary["metadata_errors"],
        )
        self.assertIn("reward_item_detail_missing:3:item-0", summary["metadata_errors"])
        self.assertFalse(summary["schema_valid"])

    def test_parser_does_not_mutate_input_and_never_returns_unapproved_payload_fields(self):
        payload = make_payload()
        original = copy.deepcopy(payload)
        summary = build_progression_api_evidence_summary(
            payload, expected_ui_thresholds=THRESHOLDS,
        )
        self.assertEqual(payload, original)
        self.assertNotIn("balance", summary)
        self.assertNotIn("ignored_private_or_unneeded_field", str(summary))
        self.assertTrue(summary["read_only"])
        self.assertFalse(summary["claim_actions_permitted"])
        self.assertEqual(summary["claim_clicks_dispatched"], 0)
        self.assertFalse(summary["claim_history_modified"])
        self.assertFalse(summary["progression_queue_modified"])
        self.assertFalse(summary["runtime_state_loaded"])
        self.assertFalse(summary["runtime_state_persisted"])

    def test_invalid_payload_and_missing_tiers_fail_closed(self):
        invalid = build_progression_api_evidence_summary(None)
        self.assertFalse(invalid["schema_valid"])
        self.assertFalse(invalid["inventory_completeness_established"])
        self.assertEqual(invalid["inventory_errors"], ["payload_not_an_object"])

        missing = build_progression_api_evidence_summary({"id": "program"})
        self.assertFalse(missing["schema_valid"])
        self.assertFalse(missing["portal_claim_status_complete"])
        self.assertIn("tiers_read_missing_or_not_a_list", missing["inventory_errors"])


if __name__ == "__main__":
    unittest.main()
