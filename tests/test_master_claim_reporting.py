                        promotional_followups=followups, daily_cycle_summary=cycle,
                    )
                saved = json.loads(Path(summary_path).read_text(encoding="utf-8"))
                self.assertEqual(saved["report_attention_count"], 2)
                self.assertEqual(saved["promotional_followups"]["open_items"][0]["player_id_last4"], "0002")
                self.assertEqual(saved["promotional_followups"]["updated_items"][0]["player_id_last4"], "0004")
                report = (Path(folder) / "run_summary.json").read_text(encoding="utf-8")
                self.assertTrue((Path(folder) / "report.html").exists())

        attention_index = email.index("⚠️ Need attention")
        self.assertIn("<strong>2</strong>", email[attention_index:attention_index + 100])
        self.assertIn('"report_attention_count": 2', report)
        self.assertIn('"player_id_last4": "0002"', report)
        self.assertIn("Weekly Bonus", report)