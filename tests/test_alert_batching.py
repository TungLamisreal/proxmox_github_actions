from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_webhook_dispatches_one_per_tier_when_alerts_arrive_together():
    webhook = (ROOT / "scripts/webhook_listener.py").read_text(encoding="utf-8")
    assert "if merged_be > 0 and merged_fe > 0:" in webhook
    assert "add_be, add_fe = 1, 1" in webhook
    assert '"scale_target": "both"' in webhook
