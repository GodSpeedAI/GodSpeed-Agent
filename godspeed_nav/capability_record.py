"""Interpret a cited SEA-Forge capability record (#232, SPEC #201 Q30/Q37/Q40).

GodSpeed-Agent does NOT decide whether an arrangement improved. Only
``sea-forge-capability`` records improvement, from settled experiment
comparisons under declared variation (#230); this module validates a record
cited from that authority and surfaces its qualification, counts and
uncertainty exactly as recorded. ``capability_delta`` and ``method.accept``
arrive here as inputs only — they are echoed under ``inputs``, carry no
authority, and can neither promote an unproven record nor demote a proven
one. The interpretation carries ``independent_verdict: None`` by
construction: no field states a GodSpeed-Agent verdict on improvement.

Record shape (SEA-Forge ``CapabilityImprovement``, ``sea-forge-core`` types):
``version``, ``min_supporting_units``, ``min_rate`` (six-decimal fixed-point
string), ``denominator`` (eligible comparisons counted once, Q37),
``supporting`` (qualifying supportive settlements, the numerator), ``rate``,
``outcome_counts``, ``independent_units``, ``supporting_units``, ``rules``,
``contributing``, ``exclusions``, ``uncertainty`` (with
``adds_promotion_gate`` always false), ``promoted`` and ``reasons``. A full
``CapabilityRecord`` wraps it under ``improvement`` alongside its standing
``status``. Frozen thresholds for this record version: at least three
supporting settlements from separate independent units and a rate of at
least 0.70.

Fail-closed rejection:
- ``missing_capability_record`` — nothing cited, or a full record carrying
  no improvement;
- ``malformed_capability_record`` — wrong version/thresholds, wrong types,
  or internally inconsistent counts, rate, outcome breakdown or uncertainty;
- ``unproven_capability_record`` — well-formed but not proven: SEA-Forge did
  not promote it (``promoted`` false or ``reasons`` present), the frozen
  unit/rate conditions are not met on its own counts, or a full record's
  standing is neither ``proven`` nor ``metabolized``.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from godspeed_nav.schemas import DomainRuleError

IMPROVEMENT_VERSION = "cge.capability-improvement.v1"
MIN_SUPPORTING_UNITS = 3
MIN_RATE = "0.700000"

_FIXED_RE = re.compile(r"-?\d+\.\d{6}")
_UNCERTAINTY_METHODS = frozenset({"binomial", "whole_groups", "uninformative"})
_PROVEN_STATUSES = frozenset({"proven", "metabolized"})
_REQUIRED_FIELDS = (
    "version",
    "min_supporting_units",
    "min_rate",
    "denominator",
    "supporting",
    "rate",
    "outcome_counts",
    "independent_units",
    "supporting_units",
    "rules",
    "contributing",
    "exclusions",
    "uncertainty",
    "promoted",
    "reasons",
)


class CapabilityRecordError(DomainRuleError):
    """A cited SEA-Forge capability record was missing, malformed or unproven."""


def _missing(message: str) -> CapabilityRecordError:
    return CapabilityRecordError("missing_capability_record", message)


def _malformed(message: str) -> CapabilityRecordError:
    return CapabilityRecordError("malformed_capability_record", message)


def _unproven(message: str) -> CapabilityRecordError:
    return CapabilityRecordError("unproven_capability_record", message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_fixed(value: Any, field: str) -> int:
    if not isinstance(value, str) or _FIXED_RE.fullmatch(value) is None:
        raise _malformed(
            f"Cited capability record rejected: {field} must be a "
            f"six-decimal fixed-point string, got {value!r}."
        )
    sign = -1 if value.startswith("-") else 1
    whole, _, frac = value.lstrip("-").partition(".")
    return sign * (int(whole) * 1_000_000 + int(frac))


def _require_str_list(value: Any, field: str) -> list[str]:
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item for item in value
    ):
        raise _malformed(
            f"Cited capability record rejected: {field} must be a list of "
            f"non-empty strings, got {value!r}."
        )
    return value


def _require_entry_list(value: Any, field: str, fields: tuple[str, ...]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise _malformed(
            f"Cited capability record rejected: {field} must be a list, got {value!r}."
        )
    for entry in value:
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(name), str) or not entry.get(name)
            for name in fields
        ):
            raise _malformed(
                f"Cited capability record rejected: every {field} entry must "
                f"carry non-empty string fields {list(fields)}, got {entry!r}."
            )
    return value


def _validate_uncertainty(
    uncertainty: Any, *, denominator: int, rate: int, groups: int
) -> dict[str, Any]:
    if not isinstance(uncertainty, dict):
        raise _malformed(
            "Cited capability record rejected: uncertainty must be an object, "
            f"got {uncertainty!r}."
        )
    for field in ("unit", "method", "level", "estimate", "groups", "observations"):
        if field not in uncertainty:
            raise _malformed(
                f"Cited capability record rejected: uncertainty.{field} is missing."
            )
    if not isinstance(uncertainty["unit"], str) or not uncertainty["unit"]:
        raise _malformed(
            "Cited capability record rejected: uncertainty.unit must name the "
            f"declared independent sampling unit, got {uncertainty['unit']!r}."
        )
    if not isinstance(uncertainty["method"], str) or uncertainty["method"] not in _UNCERTAINTY_METHODS:
        raise _malformed(
            "Cited capability record rejected: uncertainty.method must be one "
            f"of {sorted(_UNCERTAINTY_METHODS)}, got {uncertainty['method']!r}."
        )
    # Uncertainty is reported exactly as recorded; per #230 it never gates.
    if uncertainty.get("adds_promotion_gate") is not False:
        raise _malformed(
            "Cited capability record rejected: uncertainty.adds_promotion_gate "
            f"must be false (uncertainty never adds a promotion gate), got "
            f"{uncertainty.get('adds_promotion_gate')!r}."
        )
    _parse_fixed(uncertainty["level"], "uncertainty.level")
    if _parse_fixed(uncertainty["estimate"], "uncertainty.estimate") != rate:
        raise _malformed(
            "Cited capability record rejected: uncertainty.estimate must "
            "equal the recorded rate."
        )
    if not _is_int(uncertainty["groups"]) or uncertainty["groups"] != groups:
        raise _malformed(
            "Cited capability record rejected: uncertainty.groups must equal "
            f"the number of independent units ({groups}), got "
            f"{uncertainty['groups']!r}."
        )
    if not _is_int(uncertainty["observations"]) or uncertainty["observations"] != denominator:
        raise _malformed(
            "Cited capability record rejected: uncertainty.observations must "
            f"equal the denominator ({denominator}), got "
            f"{uncertainty['observations']!r}."
        )
    lower, upper = uncertainty.get("lower"), uncertainty.get("upper")
    if (lower is None) != (upper is None):
        raise _malformed(
            "Cited capability record rejected: uncertainty lower/upper must "
            "both be present or both be absent."
        )
    if lower is not None and _parse_fixed(lower, "uncertainty.lower") > _parse_fixed(
        upper, "uncertainty.upper"
    ):
        raise _malformed(
            "Cited capability record rejected: uncertainty.lower exceeds "
            "uncertainty.upper."
        )
    if "limitation" in uncertainty and uncertainty["limitation"] is not None and not isinstance(
        uncertainty["limitation"], str
    ):
        raise _malformed(
            "Cited capability record rejected: uncertainty.limitation must be "
            f"a string or null, got {uncertainty['limitation']!r}."
        )
    return uncertainty


def validate_capability_record(record: Any) -> dict[str, Any]:
    """Validate a cited record; return the improvement object it carries.

    Accepts a bare ``CapabilityImprovement`` or a full ``CapabilityRecord``
    wrapping one under ``improvement``. Raises :class:`CapabilityRecordError`
    fail-closed on a missing, malformed or unproven record.
    """
    if not isinstance(record, dict) or not record:
        raise _missing(
            "Capability interpretation rejected: no SEA-Forge capability "
            "record was cited."
        )

    status: str | None = None
    capability_name: str | None = None
    if "improvement" in record:
        improvement = record["improvement"]
        if improvement is None:
            raise _missing(
                "Capability interpretation rejected: the cited capability "
                "record carries no improvement."
            )
        if not isinstance(improvement, dict):
            raise _malformed(
                "Cited capability record rejected: improvement must be an "
                f"object, got {improvement!r}."
            )
        status = record.get("status")
        if not isinstance(status, str) or not status:
            raise _malformed(
                "Cited capability record rejected: a full capability record "
                f"must carry a standing status, got {status!r}."
            )
        capability_name = record.get("capability_name")
        if capability_name is not None and (
            not isinstance(capability_name, str) or not capability_name
        ):
            raise _malformed(
                "Cited capability record rejected: capability_name must be a "
                f"non-empty string, got {capability_name!r}."
            )
    elif "denominator" in record or "promoted" in record:
        improvement = record
    else:
        raise _missing(
            "Capability interpretation rejected: the citation carries no "
            "SEA-Forge capability improvement."
        )

    missing_fields = [name for name in _REQUIRED_FIELDS if name not in improvement]
    if missing_fields:
        raise _malformed(
            "Cited capability record rejected: missing required fields: "
            + ", ".join(sorted(missing_fields))
            + "."
        )

    if improvement["version"] != IMPROVEMENT_VERSION:
        raise _malformed(
            "Cited capability record rejected: version must be "
            f"{IMPROVEMENT_VERSION!r}, got {improvement['version']!r}."
        )
    if not _is_int(improvement["min_supporting_units"]) or improvement[
        "min_supporting_units"
    ] != MIN_SUPPORTING_UNITS:
        raise _malformed(
            "Cited capability record rejected: min_supporting_units is frozen "
            f"at {MIN_SUPPORTING_UNITS} for {IMPROVEMENT_VERSION}, got "
            f"{improvement['min_supporting_units']!r}."
        )
    min_rate = _parse_fixed(improvement["min_rate"], "min_rate")
    if min_rate != _parse_fixed(MIN_RATE, "min_rate"):
        raise _malformed(
            "Cited capability record rejected: min_rate is frozen at "
            f"{MIN_RATE} for {IMPROVEMENT_VERSION}, got "
            f"{improvement['min_rate']!r}."
        )

    denominator, supporting = improvement["denominator"], improvement["supporting"]
    if not _is_int(denominator) or denominator < 0 or not _is_int(supporting) or supporting < 0:
        raise _malformed(
            "Cited capability record rejected: denominator and supporting "
            f"must be non-negative integers, got {denominator!r}/{supporting!r}."
        )
    if supporting > denominator:
        raise _malformed(
            "Cited capability record rejected: supporting numerator "
            f"({supporting}) exceeds the denominator ({denominator})."
        )
    rate = _parse_fixed(improvement["rate"], "rate")
    expected_rate = supporting * 1_000_000 // denominator if denominator else 0
    if rate != expected_rate:
        raise _malformed(
            "Cited capability record rejected: rate must equal supporting/"
            f"denominator at six-decimal fixed point ({expected_rate}), got "
            f"{improvement['rate']!r}."
        )

    outcome_counts = improvement["outcome_counts"]
    if not isinstance(outcome_counts, dict) or any(
        not isinstance(key, str) or not key or not _is_int(value) or value < 0
        for key, value in outcome_counts.items()
    ):
        raise _malformed(
            "Cited capability record rejected: outcome_counts must map "
            f"outcome names to non-negative integer counts, got {outcome_counts!r}."
        )
    if sum(outcome_counts.values()) != denominator:
        raise _malformed(
            "Cited capability record rejected: outcome breakdown must sum to "
            f"the denominator ({denominator}), got {outcome_counts!r}."
        )
    if outcome_counts.get("supported", 0) != supporting:
        raise _malformed(
            "Cited capability record rejected: the supported outcome count "
            f"must equal the supporting numerator ({supporting}), got "
            f"{outcome_counts!r}."
        )

    independent_units = _require_str_list(improvement["independent_units"], "independent_units")
    supporting_units = _require_str_list(improvement["supporting_units"], "supporting_units")
    _require_str_list(improvement["rules"], "rules")
    if len(set(independent_units)) != len(independent_units) or len(set(supporting_units)) != len(
        supporting_units
    ):
        raise _malformed(
            "Cited capability record rejected: independent_units and "
            "supporting_units must not repeat a unit."
        )
    if not set(supporting_units) <= set(independent_units):
        raise _malformed(
            "Cited capability record rejected: supporting_units must be a "
            "subset of independent_units."
        )

    contributing = _require_entry_list(
        improvement["contributing"],
        "contributing",
        ("settlement_id", "comparison", "unit", "rule", "outcome"),
    )
    if any(entry["outcome"] != "supported" for entry in contributing):
        raise _malformed(
            "Cited capability record rejected: contributing settlements are "
            "the qualifying supportive settlements and must be 'supported'."
        )
    if {entry["unit"] for entry in contributing} != set(supporting_units):
        raise _malformed(
            "Cited capability record rejected: supporting_units must be "
            "exactly the units of the contributing settlements."
        )
    if len({entry["comparison"] for entry in contributing}) != supporting:
        raise _unproven(
            "Cited capability record rejected: each supporting settlement "
            "must cite a distinct comparison (one comparison counts once)."
        )
    _unit_by_comparison: dict[str, str] = {}
    for entry in contributing:
        _previous_unit = _unit_by_comparison.setdefault(entry["comparison"], entry["unit"])
        if _previous_unit != entry["unit"]:
            raise _unproven(
                "Cited capability record rejected: one comparison must not "
                "be cited under more than one independent unit."
            )
    _require_entry_list(
        improvement["exclusions"], "exclusions", ("comparison", "unit", "outcome", "reason")
    )

    if not isinstance(improvement["promoted"], bool):
        raise _malformed(
            "Cited capability record rejected: promoted must be a boolean, "
            f"got {improvement['promoted']!r}."
        )
    reasons = _require_str_list(improvement["reasons"], "reasons")

    _validate_uncertainty(
        improvement["uncertainty"],
        denominator=denominator,
        rate=rate,
        groups=len(independent_units),
    )

    # Well-formed but unproven: fail closed on SEA-Forge's own standing.
    if status is not None and status not in _PROVEN_STATUSES:
        raise _unproven(
            "Cited capability record rejected: standing "
            f"{status!r} is not proven (expected 'proven' or 'metabolized')."
        )
    if not improvement["promoted"] or reasons:
        raise _unproven(
            "Cited capability record rejected: SEA-Forge did not promote "
            f"this improvement (promoted={improvement['promoted']!r}, "
            f"reasons={reasons!r})."
        )
    if denominator == 0:
        raise _unproven(
            "Cited capability record rejected: no eligible comparisons; "
            "nothing is proven."
        )
    if len(supporting_units) < improvement["min_supporting_units"]:
        raise _unproven(
            "Cited capability record rejected: fewer than "
            f"{improvement['min_supporting_units']} supporting settlements "
            f"from separate independent units, got {len(supporting_units)}."
        )
    if rate < min_rate:
        raise _unproven(
            "Cited capability record rejected: rate "
            f"{improvement['rate']!r} is below the frozen threshold {MIN_RATE}."
        )

    return {
        "improvement": improvement,
        "status": status,
        "capability_name": capability_name,
    }


def interpret_capability_record(
    record: Any,
    *,
    capability_delta: Any = None,
    method_accept: Any = None,
) -> dict[str, Any]:
    """Validate a cited SEA-Forge capability record and interpret it.

    Surfaces qualification, numerator, denominator, outcome breakdown and
    uncertainty exactly as the record states them. Issues no independent
    verdict: ``capability_delta`` and ``method_accept`` are carried as
    inputs only and never qualify the interpretation.
    """
    validated = validate_capability_record(record)
    improvement = validated["improvement"]
    return {
        "source": "sea-forge-capability",
        "record_version": improvement["version"],
        "capability_name": validated["capability_name"],
        "qualification": {
            "status": validated["status"],
            "promoted": improvement["promoted"],
            "reasons": deepcopy(improvement["reasons"]),
        },
        "numerator": improvement["supporting"],
        "denominator": improvement["denominator"],
        "rate": improvement["rate"],
        "thresholds": {
            "min_supporting_units": improvement["min_supporting_units"],
            "min_rate": improvement["min_rate"],
        },
        "outcome_breakdown": deepcopy(improvement["outcome_counts"]),
        "uncertainty": deepcopy(improvement["uncertainty"]),
        "independent_units": deepcopy(improvement["independent_units"]),
        "supporting_units": deepcopy(improvement["supporting_units"]),
        "rules": deepcopy(improvement["rules"]),
        "contributing": deepcopy(improvement["contributing"]),
        "exclusions": deepcopy(improvement["exclusions"]),
        "inputs": {
            "capability_delta": deepcopy(capability_delta),
            "method_accept": deepcopy(method_accept),
        },
        "independent_verdict": None,
    }
