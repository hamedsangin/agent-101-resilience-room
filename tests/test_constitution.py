from __future__ import annotations

import pytest
from backend.constitution import verify_constitution, verify_plan_against_constitution


@pytest.fixture
def base_evidence():
    return {
        "E1": {"id": "E1", "status": "accepted", "summary": "Open-Meteo 34C"},
        "E2": {"id": "E2", "status": "accepted", "summary": "Meteo sunny"},
        "E3": {"id": "E3", "status": "accepted", "summary": "San Maurizio ER 88%"},
        "E4": {"id": "E4", "status": "accepted", "summary": "Traffic flow moderate"},
        "E5": {"id": "E5", "status": "accepted", "summary": "SASA buses on schedule"},
        "E6": {"id": "E6", "status": "accepted", "summary": "Parking 370 free spaces"},
        "E7": {"id": "E7", "status": "accepted", "summary": "Events 5000 attendance"},
        "E8": {"id": "E8", "status": "accepted", "summary": "Venues Waltherplatz"},
        "E9": {"id": "E9", "status": "accepted", "summary": "Civil protection depot"},
    }


def test_constitution_uncited_triggers_human_escalation(base_evidence):
    """
    Test constitutional requirement: Whenever there is an answer/measure
    without an evidence citation, invoke the human (Article 2).
    """
    plan = {
        "id": "P1",
        "name": "Uncited Plan",
        "total_cost_eur": 12000.0,
        "measures": [
            {
                "department": "health",
                "type": "cooling_station",
                "title": "Misting Station",
                "description": "Deploy cooling misting station",
                "cites": [],  # UNCITED!
                "cost_eur": 2500.0,
            },
            {
                "department": "health",
                "type": "heat_warning",
                "title": "Public Warning",
                "description": "Bilingual heat notice",
                "text_it": "Allerta caldo",
                "text_de": "Hitzewarnung",
                "cites": ["E1"],
                "cost_eur": 500.0,
            },
        ],
    }

    result = verify_plan_against_constitution(plan, base_evidence, threat="heatwave", budget_limit_eur=40000.0)

    assert result["verdict"] == "needs_human"
    assert result["articles_checked"]["A2_transparency"] == "needs_human"
    assert len(result["human_escalations"]) >= 1
    assert result["human_escalations"][0]["action"] == "invoke_human"
    assert result["human_escalations"][0]["rule"] == "must_cite"
    assert "Misting Station" in result["human_escalations"][0]["measure"]


def test_constitution_rejected_evidence_triggers_block(base_evidence):
    """Test Article 2: Citing evidence that was rejected by ministry triggers block."""
    base_evidence["E1"]["status"] = "rejected"

    plan = {
        "id": "P1",
        "name": "Plan with rejected evidence",
        "total_cost_eur": 5000.0,
        "measures": [
            {
                "department": "health",
                "type": "heat_warning",
                "title": "Public Warning",
                "cites": ["E1"],  # Rejected!
                "cost_eur": 500.0,
                "text_it": "Allerta",
                "text_de": "Warnung",
            }
        ],
    }

    result = verify_plan_against_constitution(plan, base_evidence, threat="heatwave")
    assert result["verdict"] == "block"
    assert result["articles_checked"]["A2_transparency"] == "block"


def test_constitution_budget_exceeded_triggers_mayor_escalation(base_evidence):
    """Test Article 5: Budget exceeding 40,000 EUR triggers needs_human for Mayor approval."""
    plan = {
        "id": "P1",
        "name": "Expensive Plan",
        "total_cost_eur": 45000.0,  # Exceeds 40,000!
        "measures": [
            {
                "department": "health",
                "type": "cooling_station",
                "title": "Massive Cooling Setup",
                "cites": ["E9"],
                "cost_eur": 44000.0,
            },
            {
                "department": "health",
                "type": "heat_warning",
                "title": "Public Warning",
                "cites": ["E1"],
                "cost_eur": 1000.0,
                "text_it": "Attenzione",
                "text_de": "Achtung",
            },
        ],
    }

    result = verify_plan_against_constitution(plan, base_evidence, threat="heatwave", budget_limit_eur=40000.0)
    assert result["verdict"] == "needs_human"
    assert result["articles_checked"]["A5_budget"] == "needs_human"
    assert any(esc["action"] == "escalate_to_mayor" for esc in result["human_escalations"])


def test_constitution_flood_scenario_compliance(base_evidence):
    """Test that a flood plan with road closures and civil protection passes code checks."""
    plan = {
        "id": "P1",
        "name": "Talvera Containment Plan",
        "total_cost_eur": 15000.0,
        "measures": [
            {
                "department": "mobility",
                "type": "road_closure",
                "title": "Close Talvera Promenade Roads",
                "cites": ["E4"],
                "cost_eur": 2000.0,
            },
            {
                "department": "operations",
                "type": "staff_deployment",
                "title": "Deploy Sandbag Barriers",
                "cites": ["E9"],
                "cost_eur": 12000.0,
            },
            {
                "department": "health",
                "type": "public_notice",
                "title": "Flood Alert",
                "cites": ["E1"],
                "text_it": "Allerta piena torrente Talvera",
                "text_de": "Hochwasserwarnung Talfer",
                "cost_eur": 1000.0,
            },
        ],
    }

    result = verify_plan_against_constitution(plan, base_evidence, threat="flood", budget_limit_eur=40000.0)
    assert result["verdict"] == "pass"
    assert all(status == "pass" for status in result["articles_checked"].values())
    assert len(result["human_escalations"]) == 0
