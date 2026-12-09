"""Ticket #232: GodSpeed-Agent interprets a cited SEA-Forge capability record.

Seam under test: ``godspeed_nav.capability_record.interpret_capability_record``
(and its runtime/reporting surfaces). The record shape mirrors SEA-Forge #230
(``CapabilityImprovement``, version ``cge.capability-improvement.v1``): frozen
floor of 3 supporting independent units, frozen rate threshold 0.700000 under
Q37 accounting (each eligible comparison once in the denominator, only a
qualifying supportive settlement in the numerator), uncertainty reported
exactly as recorded and never adding a promotion gate.

GodSpeed-Agent surfaces qualification/counts/uncertainty as recorded; it
issues no independent verdict on improvement, and ``capability_delta`` /
``method.accept`` inputs never promote an unproven record.
"""

from copy import deepcopy
from pathlib import Path

import pytest

from godspeed_nav.capability_record import (
    CapabilityRecordError,
    interpret_capability_record,
)
from godspeed_nav.reports import generate_developmental_report
from godspeed_nav.runtime import NavigationRuntime


def _promoted_improvement() -> dict:
    return {
        "version": "cge.capability-improvement.v1",
        "min_supporting_units": 3,
        "min_rate": "0.700000",
        "denominator": 4,
        "supporting": 3,
        "rate": "0.750000",
        "outcome_counts": {"failed": 1, "supported": 3},
        "independent_units": ["unit-1", "unit-2", "unit-3", "unit-4"],
        "supporting_units": ["unit-1", "unit-2", "unit-3"],
        "rules": ["paired-repeat-v1"],
        "contributing": [
            {
                "settlement_id": f"set-{i}",
                "comparison": f"sea-forge:comparison:c{i}@1",
                "unit": f"unit-{i}",
                "rule": "paired-repeat-v1",
                "outcome": "supported",
            }
            for i in (1, 2, 3)
        ],
        "exclusions": [],
        "uncertainty": {
            "unit": "unit-1,unit-2,unit-3,unit-4",
            "method": "binomial",
            "level": "0.950000",
            "estimate": "0.750000",
            "lower": "0.325649",
            "upper": "1.000000",
            "groups": 4,
            "observations": 4,
            "adds_promotion_gate": False,
        },
        "promoted": True,
        "reasons": [],
    }


def _full_record(status: str = "proven") -> dict:
    return {
        "version": "1",
        "capability_name": "report-loop",
        "first_seen": "2026-12-01T00:00:00Z",
        "last_seen": "2026-12-02T00:00:00Z",
        "counts": {"accepted": 3, "rejected": 0, "escalated": 0},
        "status": status,
        "promotion_policy_ref": "default_v02",
        "promotion_policy_sha256": "abc",
        "qualifying": {
            "declaration_count": 3,
            "total_weight": "2.400000",
            "accepted_weight": "2.400000",
            "regression_weight": "0.000000",
        },
        "variation": {
            "required_dimensions": [],
            "covered_values": {},
            "coverage_ratio": "1.000000",
        },
        "recovery": {
            "required_disruptions": [],
            "recovered_disruptions": [],
            "recovery_ratio": "1.000000",
        },
        "orchestration": {
            "baseline_burden": None,
            "current_burden": None,
            "reduction": None,
        },
        "confidence": "1.000000",
        "contraction_reasons": [],
        "evidence_sample": [],
        "improvement": _promoted_improvement(),
        "rebuilt_at": "2026-12-02T00:00:00Z",
    }


def test_valid_bare_improvement_record_is_interpreted_and_surfaced_verbatim():
    record = _promoted_improvement()
    out = interpret_capability_record(record)
    assert out["source"] == "sea-forge-capability"
    assert out["record_version"] == "cge.capability-improvement.v1"
    assert out["qualification"] == {"promoted": True, "reasons": [], "status": None}
    assert out["numerator"] == 3
    assert out["denominator"] == 4
    assert out["rate"] == "0.750000"
    assert out["outcome_breakdown"] == {"failed": 1, "supported": 3}
    assert out["uncertainty"] == record["uncertainty"]
    assert out["supporting_units"] == ["unit-1", "unit-2", "unit-3"]
    assert out["contributing"] == record["contributing"]


def test_valid_full_capability_record_surfaces_standing_as_recorded():
    out = interpret_capability_record(_full_record())
    assert out["qualification"]["status"] == "proven"
    assert out["qualification"]["promoted"] is True
    assert out["capability_name"] == "report-loop"
    assert out["numerator"] == 3 and out["denominator"] == 4


def test_interpretation_issues_no_independent_improvement_verdict():
    out = interpret_capability_record(_promoted_improvement())
    assert out["independent_verdict"] is None
    for key in ("improved", "verdict", "improvement_verdict", "promoted_by_gsa"):
        assert key not in out


@pytest.mark.parametrize("missing", [None, {}, [], "not-a-record"])
def test_missing_record_is_rejected(missing):
    with pytest.raises(CapabilityRecordError) as err:
        interpret_capability_record(missing)
    assert err.value.code == "missing_capability_record"


def test_record_without_improvement_is_rejected():
    record = _full_record()
    del record["improvement"]
    with pytest.raises(CapabilityRecordError) as err:
        interpret_capability_record(record)
    assert err.value.code == "missing_capability_record"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(version="cge.capability-improvement.v999"),
        lambda r: r.update(min_rate="0.500000"),  # doctored frozen threshold
        lambda r: r.update(min_supporting_units=1),
        lambda r: r.update(supporting=5),  # numerator > denominator
        lambda r: r.update(rate="0.900000"),  # inconsistent with 3/4
        lambda r: r.update(outcome_counts={"supported": 3}),  # sum != denominator
        lambda r: r.update(supporting=2),  # inconsistent supported count
        lambda r: r["uncertainty"].update(adds_promotion_gate=True),
        lambda r: r["uncertainty"].update(method="made_up"),
        lambda r: r["uncertainty"].update(method=[]),
        lambda r: r["uncertainty"].update(method={}),
        lambda r: r.pop("uncertainty"),
        lambda r: r.pop("denominator"),
    ],
)
def test_malformed_record_is_rejected(mutate):
    record = _promoted_improvement()
    mutate(record)
    with pytest.raises(CapabilityRecordError) as err:
        interpret_capability_record(record)
    assert err.value.code == "malformed_capability_record"


def _forge_fewer_units(record: dict) -> None:
    # Internally consistent but forged promoted=true with only two units.
    record["supporting_units"] = ["unit-1", "unit-2"]
    record["contributing"] = record["contributing"][:2]


def _forge_low_rate(record: dict) -> None:
    record["supporting"] = 2
    record["rate"] = "0.500000"
    record["outcome_counts"] = {"failed": 2, "supported": 2}
    record["supporting_units"] = ["unit-1", "unit-2"]
    record["contributing"] = record["contributing"][:2]
    record["uncertainty"]["estimate"] = "0.500000"
    record["uncertainty"]["lower"] = "0.100000"
    record["uncertainty"]["upper"] = "0.900000"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.update(promoted=False, reasons=["rate_below_threshold"]),
        lambda r: r.update(promoted=False, reasons=[]),
        _forge_fewer_units,
        _forge_low_rate,
    ],
)
def test_unproven_record_is_rejected_fail_closed(mutate):
    record = _promoted_improvement()
    mutate(record)
    with pytest.raises(CapabilityRecordError) as err:
        interpret_capability_record(record)
    assert err.value.code == "unproven_capability_record"


def test_repeated_comparison_cannot_satisfy_the_supporting_unit_gate():
    record = _promoted_improvement()
    for entry in record["contributing"]:
        entry["comparison"] = "sea-forge:comparison:c1@1"
    with pytest.raises(CapabilityRecordError) as err:
        interpret_capability_record(record)
    assert err.value.code == "unproven_capability_record"


def test_full_record_without_proven_standing_is_unproven():
    with pytest.raises(CapabilityRecordError) as err:
        interpret_capability_record(_full_record(status="demonstrated"))
    assert err.value.code == "unproven_capability_record"


def test_capability_delta_and_method_accept_are_inputs_not_authority():
    # Inputs claiming success cannot promote an unproven record.
    unproven = _promoted_improvement()
    unproven["promoted"] = False
    unproven["reasons"] = ["fewer_than_three_supporting_units"]
    with pytest.raises(CapabilityRecordError):
        interpret_capability_record(
            unproven,
            capability_delta={"report-loop": "improved"},
            method_accept={"accepted": True},
        )
    # Inputs claiming failure cannot demote or alter a proven record; they
    # are echoed as inputs only, never as authority over the qualification.
    out = interpret_capability_record(
        _promoted_improvement(),
        capability_delta={"report-loop": "regressed"},
        method_accept={"accepted": False},
    )
    assert out["qualification"]["promoted"] is True
    assert out["inputs"] == {
        "capability_delta": {"report-loop": "regressed"},
        "method_accept": {"accepted": False},
    }
    assert out["independent_verdict"] is None


def test_runtime_surfaces_interpretation_and_report_includes_it(tmp_path: Path):
    storage = tmp_path / ".godspeed-harness"
    runtime = NavigationRuntime(storage)
    out = runtime.interpret_cited_capability_record(
        _full_record(), capability_delta={"report-loop": "active"}
    )
    assert out["qualification"]["status"] == "proven"
    assert out["independent_verdict"] is None

    report = generate_developmental_report(storage)
    stored = report["capability_record_interpretations"]
    assert len(stored) == 1
    assert stored[0]["numerator"] == 3
    assert stored[0]["uncertainty"] == _promoted_improvement()["uncertainty"]

    direct = generate_developmental_report(storage, capability_record=_full_record())
    assert direct["capability_record"]["denominator"] == 4
    assert direct["capability_record"]["outcome_breakdown"] == {
        "failed": 1,
        "supported": 3,
    }


def test_report_rejects_unproven_cited_record(tmp_path: Path):
    record = _full_record()
    record["improvement"]["promoted"] = False
    record["improvement"]["reasons"] = ["rate_below_threshold"]
    with pytest.raises(CapabilityRecordError):
        generate_developmental_report(tmp_path / ".godspeed-harness", capability_record=record)


def test_inputs_are_copied_not_aliased():
    record = _promoted_improvement()
    delta = {"report-loop": "active"}
    out = interpret_capability_record(record, capability_delta=delta)
    delta["report-loop"] = "mutated"
    record["uncertainty"]["method"] = "mutated"
    assert out["inputs"]["capability_delta"] == {"report-loop": "active"}
    assert out["uncertainty"]["method"] == "binomial"
    assert out["uncertainty"] is not record["uncertainty"]
