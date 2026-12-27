"""Tests for UnderCover's payout rules and API operation."""

from backend.main import PayoutRequest, calculate_payout
from backend.payout import Line, work_out_payout


def test_payout_applies_reimbursement_deductible_and_cap():
    policy = {
        "plan": "economy",
        "travelers": [{"name": "A"}],
        "add_ons": [],
        "trip": {"trip_cost": 500},
    }
    result = work_out_payout(
        policy,
        "baggage",
        [
            Line(
                description="Suitcase and contents",
                amount=1200,
                quantity=1,
                kind="expense",
            )
        ],
        100,
    )
    assert result["payout"] == 750
    assert result["needs_sign_off"] is False
    assert [entry["amount"] for entry in result["calculation"]] == [
        1200,
        -100,
        -100,
        -250,
    ]


def test_payout_operation_returns_calculation_and_signoff_flag():
    result = calculate_payout(
        PayoutRequest(
            policy_id="POL-2003",
            benefit="emergency_medical",
            lines=[
                Line(
                    description="Hospital bill",
                    amount=3800,
                    quantity=1,
                    kind="expense",
                    nights=0,
                    hours=0,
                )
            ],
            paid_by_others=0,
        )
    )
    assert result["needs_sign_off"] is True
    assert result["payout"] > 1000


def test_payout_covers_item_limits_zero_and_signoff_boundary():
    policy = {
        "plan": "economy",
        "travelers": [{"name": "A"}],
        "add_ons": [],
        "trip": {"trip_cost": 5000},
    }
    limited = work_out_payout(
        policy,
        "baggage",
        [
            Line(
                description="Coat",
                amount=400,
                quantity=2,
                kind="item",
            )
        ],
    )
    assert limited["calculation"][0]["amount"] == 300
    assert limited["payout"] == 200
    assert not limited["needs_sign_off"]

    zero = work_out_payout(
        policy,
        "trip_delay",
        [Line(description="Taxi", amount=50, kind="expense")],
        paid_by_others=75,
    )
    assert zero["payout"] == 0
    assert zero["calculation"][-1]["step"] == "Nothing is left to pay"

    threshold = work_out_payout(
        policy,
        "emergency_medical",
        [Line(description="Medical bill", amount=1100, kind="expense")],
    )
    assert threshold["payout"] == 1000
    assert not threshold["needs_sign_off"]
