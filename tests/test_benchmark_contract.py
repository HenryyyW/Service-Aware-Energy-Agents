"""Mutation and release-contract tests for src/benchmark_contract.py.

Every positive fixture below mirrors a shape the current runtime emits, except
for the release provenance fields that the protected supervisor adds at the
result root.  Each negative case mutates one identity or arithmetic relation.
"""

import copy
import json

import pytest

from src.benchmark_contract import (
    RELEASE_IDENTITY_FIELDS,
    artifact_set_errors,
    approval_identity_errors,
    approval_path,
    approval_schema_errors,
    read_approval,
    receipt_errors,
    reconcile_release_artifacts,
    validate_market_artifact,
    validate_p2p_artifact,
    validate_result_artifact,
    validate_settlement_artifact,
)

COMMIT = "532511f9d3d9344fedeaf6aa6219db5ae61b3581"
CONFIG_DIGEST = "a" * 64
LOCK_DIGEST = "b" * 64
INVENTORY_DIGEST = "c" * 64
ARTIFACT_DIGEST = "d" * 64
APPROVAL_DIGEST = "e" * 64
MEMBERS = ("building_0", "building_1", "building_2")
CONFIG_INPUT_KEY = "config/scenario.yaml"
POLICY_INPUT_KEY = "policy/environment.yaml"
ENVIRONMENT_INPUT_KEY = "environment/uv.lock"


def _external_grid():
    return {
        "residual_pool_semantics": "unmatched_p2p_energy_remains_on_grid",
        "members": {
            "building_0": {
                "baseline_import_kw": 4.0,
                "baseline_export_kw": 0.0,
                "matched_p2p_import_kw": 4.0,
                "matched_p2p_export_kw": 0.0,
                "grid_import_kw": 0.0,
                "grid_export_kw": 0.0,
            },
            "building_1": {
                "baseline_import_kw": 0.0,
                "baseline_export_kw": 4.0,
                "matched_p2p_import_kw": 0.0,
                "matched_p2p_export_kw": 4.0,
                "grid_import_kw": 0.0,
                "grid_export_kw": 0.0,
            },
            "building_2": {
                "baseline_import_kw": 0.0,
                "baseline_export_kw": 0.0,
                "matched_p2p_import_kw": 0.0,
                "matched_p2p_export_kw": 0.0,
                "grid_import_kw": 0.0,
                "grid_export_kw": 0.0,
            },
        },
        "residual_pool_kwh": 0.0,
    }


def _market():
    return {
        "timestep": 0,
        "market_type": "uniform_price",
        "clearing_price": 0.2,
        "trades": {
            "building_0": 4.0,
            "building_1": -4.0,
            "building_2": 0.0,
        },
        "settlements": {
            "building_0": -0.2,
            "building_1": 0.2,
            "building_2": 0.0,
        },
        "total_volume_kwh": 1.0,
        "external_grid": _external_grid(),
    }


def _p2p_orders():
    return [
        {
            "order_id": "order_1",
            "building_id": "building_0",
            "side": "buy",
            "price_per_kwh": 0.30,
            "quantity_kwh": 1.0,
            "filled_quantity_kwh": 1.0,
            "timestamp": 0,
            "status": "filled",
        },
        {
            "order_id": "order_2",
            "building_id": "building_1",
            "side": "sell",
            "price_per_kwh": 0.10,
            "quantity_kwh": 1.0,
            "filled_quantity_kwh": 1.0,
            "timestamp": 0,
            "status": "filled",
        },
    ]


def _bilateral_trade():
    return {
        "trade_id": "trade_1",
        "buyer_id": "building_0",
        "seller_id": "building_1",
        "buyer_order_id": "order_1",
        "seller_order_id": "order_2",
        "price_per_kwh": 0.2,
        "quantity_kwh": 1.0,
        "timestamp": 0,
        "buyer_payment_usd": 0.2,
        "seller_revenue_usd": 0.2,
    }


def _p2p_market():
    artifact = _market()
    artifact.update(
        {
            "market_type": "p2p",
            "orders": _p2p_orders(),
            "bilateral_trades": [_bilateral_trade()],
            "settlements": {"building_0": -0.2, "building_1": 0.2},
        }
    )
    return artifact


def _member_settlement(
    member,
    *,
    net=0.0,
    bought=0.0,
    sold=0.0,
    grid_import=0.0,
    grid_export=0.0,
    baseline_import=0.0,
    baseline_export=0.0,
    peak=0.0,
    baseline_peak=0.0,
    rate=0.0,
    demand=0.0,
    baseline_demand=0.0,
    import_cost=0.0,
    export_revenue=0.0,
    baseline_import_cost=0.0,
    baseline_export_revenue=0.0,
    community_import_cost=0.0,
    community_export_revenue=0.0,
    community_import=0.0,
    community_export=0.0,
    cost_basis="tariff",
    baseline_bill=0.0,
    actual_grid_bill=0.0,
    actual_total_bill=0.0,
    savings=0.0,
    self_sufficiency=1.0,
):
    return {
        "net_settlement": net,
        "total_bought_kwh": bought,
        "total_sold_kwh": sold,
        "total_grid_import_kwh": grid_import,
        "total_grid_export_kwh": grid_export,
        "baseline_grid_import_kwh": baseline_import,
        "baseline_grid_export_kwh": baseline_export,
        "peak_grid_import_kw": peak,
        "baseline_peak_grid_import_kw": baseline_peak,
        "demand_charge_rate": rate,
        "actual_demand_charge": demand,
        "baseline_demand_charge": baseline_demand,
        "total_grid_import_cost": import_cost,
        "total_grid_export_revenue": export_revenue,
        "baseline_grid_import_cost": baseline_import_cost,
        "baseline_grid_export_revenue": baseline_export_revenue,
        "total_community_import_cost": community_import_cost,
        "total_community_export_revenue": community_export_revenue,
        "total_community_import_kwh": community_import,
        "total_community_export_kwh": community_export,
        "cost_basis": cost_basis,
        "lmp_cost_usd": 0.0,
        "lmp_revenue_usd": 0.0,
        "interval_settlements": {"0": net},
        "metadata": {
            "baseline_grid_bill": baseline_bill,
            "actual_grid_bill": actual_grid_bill,
            "actual_total_bill": actual_total_bill,
            "savings_vs_baseline": savings,
            "self_sufficiency": self_sufficiency,
        },
    }


def _settlement():
    return {
        "building_settlements": {
            "building_0": _member_settlement(
                "building_0",
                net=-0.2,
                bought=1.0,
                grid_import=1.0,
                baseline_import=2.0,
                peak=4.0,
                baseline_peak=8.0,
                rate=0.5,
                demand=2.0,
                baseline_demand=4.0,
                import_cost=0.15,
                baseline_import_cost=0.3,
                community_import_cost=0.2,
                community_import=1.0,
                baseline_bill=4.3,
                actual_grid_bill=2.15,
                actual_total_bill=2.35,
                savings=1.95,
                self_sufficiency=0.5,
            ),
            "building_1": _member_settlement(
                "building_1",
                net=0.2,
                sold=1.0,
                grid_export=0.0,
                baseline_export=1.0,
                baseline_export_revenue=0.05,
                community_export_revenue=0.2,
                community_export=1.0,
                baseline_bill=-0.05,
                actual_grid_bill=0.0,
                actual_total_bill=-0.2,
                savings=0.15,
                self_sufficiency=1.0,
            ),
            "building_2": _member_settlement("building_2"),
        },
        "interval_results": [
            {
                "interval_idx": 0,
                "start_timestep": 0,
                "end_timestep": 0,
                "building_settlements": {
                    "building_0": -0.2,
                    "building_1": 0.2,
                    "building_2": 0.0,
                },
                "avg_clearing_price": 0.2,
                "total_volume_kwh": 1.0,
            }
        ],
        "total_community_volume_kwh": 1.0,
        "total_community_revenue": 0.0,
        "metadata": {
            "num_intervals": 1,
            "settlement_interval_timesteps": 1,
            "timestep_minutes": 15,
            "market_type": "uniform_price",
        },
    }


def _result_member(settlement_row):
    metadata = settlement_row["metadata"]
    return {
        "baseline_grid_bill": metadata["baseline_grid_bill"],
        "actual_grid_bill": metadata["actual_grid_bill"],
        "actual_total_bill": metadata["actual_total_bill"],
        "settlement_savings": metadata["savings_vs_baseline"],
        "baseline_grid_import_kwh": settlement_row["baseline_grid_import_kwh"],
        "baseline_grid_export_kwh": settlement_row["baseline_grid_export_kwh"],
        "grid_import_kwh": settlement_row["total_grid_import_kwh"],
        "grid_export_kwh": settlement_row["total_grid_export_kwh"],
        "grid_import_cost": settlement_row["total_grid_import_cost"],
        "grid_export_revenue": settlement_row["total_grid_export_revenue"],
        "demand_charge": settlement_row["actual_demand_charge"],
        "community_import_cost": settlement_row["total_community_import_cost"],
        "community_export_revenue": settlement_row["total_community_export_revenue"],
        "net_settlement": settlement_row["net_settlement"],
    }


def _result():
    settlement = _settlement()
    per_member = {
        member: _result_member(row)
        for member, row in settlement["building_settlements"].items()
    }
    return {
        "run_id": "release_run",
        "scenario_id": "scenario_d",
        "random_seed": 42,
        "scenario_config_sha256": CONFIG_DIGEST,
        "git_commit": COMMIT,
        "pricing_regime": "pool_tou",
        "cost_basis": "tariff",
        "status": "completed",
        "controller_type": "rule_based",
        "controller_config": {},
        "energy_sharing": {
            "market_type": "uniform_price",
            "timestep_minutes": 15,
            "total_community_volume_kwh": 1.0,
            "total_community_revenue": 0.0,
            "baseline_grid_bill": 4.25,
            "actual_grid_bill": 2.15,
            "actual_total_bill": 2.15,
            "total_savings_vs_baseline": 2.1,
            "per_member": per_member,
        },
    }


def _manifest():
    return {
        "run_id": "release_run",
        "scenario_id": "scenario_d",
        "random_seed": 42,
        "scenario_config_sha256": CONFIG_DIGEST,
        "git_commit": COMMIT,
        "pricing_regime": "pool_tou",
        "cost_basis": "tariff",
        "git_dirty": False,
        "python": "3.11.17",
        "timestep_minutes": 15,
    }


def _approval(
    tmp_path,
    *,
    plan="primary",
    phase="main",
    subset="subset_a",
    approval_id="approval_1",
):
    return {
        "status": "approved",
        "launch_approved": True,
        "approval_id": approval_id,
        "reviewed_commit": COMMIT,
        "plan": plan,
        "phase": phase,
        "subset": subset,
        "plan_id": "plan_2026_11_23",
        "inventory_sha256": INVENTORY_DIGEST,
        "output_dir": str(tmp_path / "runs" / plan / phase / subset),
        "max_steps": 168,
        "retries": 0,
        "python_version": "3.11.17",
        "environment_lock_sha256": LOCK_DIGEST,
        "approver": "release-owner",
        "approved_at": "2026-11-23T12:00:00+00:00",
        "experiment_module": "experiments.run_experiment",
        "input_bindings": {
            CONFIG_INPUT_KEY: {
                "path": str(tmp_path / "configs" / "scenario.yaml"),
                "sha256": CONFIG_DIGEST,
            },
            POLICY_INPUT_KEY: {
                "path": str(tmp_path / "configs" / "policy.yaml"),
                "sha256": LOCK_DIGEST,
            },
            ENVIRONMENT_INPUT_KEY: {
                "path": str(tmp_path / "environment" / "uv.lock"),
                "sha256": LOCK_DIGEST,
            },
        },
        "fallback_approved": False,
    }


def _receipt(tmp_path, approval, *, phase="main", subset="subset_a", invocation=None):
    invocation_id = invocation or f"{approval['plan']}:{phase}:{subset}"
    input_bindings = copy.deepcopy(approval["input_bindings"])
    artifact_hashes = {
        key: binding["sha256"] for key, binding in input_bindings.items()
    }
    artifact_hashes.update(
        {
            "result.json": ARTIFACT_DIGEST,
            "manifest.json": ARTIFACT_DIGEST,
        }
    )
    return {
        "receipt_id": f"receipt_{invocation_id}",
        "invocation_id": invocation_id,
        "status": "completed",
        "plan": approval["plan"],
        "phase": phase,
        "subset": subset,
        "plan_id": approval["plan_id"],
        "reviewed_commit": approval["reviewed_commit"],
        "output_dir": approval["output_dir"],
        "inventory_sha256": approval["inventory_sha256"],
        "approval_path": str(
            tmp_path / "approvals" / f"{approval['approval_id']}.json"
        ),
        "approval_file_sha256": APPROVAL_DIGEST,
        "config_path": input_bindings[CONFIG_INPUT_KEY]["path"],
        "config_sha256": input_bindings[CONFIG_INPUT_KEY]["sha256"],
        "policy_path": input_bindings[POLICY_INPUT_KEY]["path"],
        "policy_sha256": input_bindings[POLICY_INPUT_KEY]["sha256"],
        "started_at": "2026-11-23T12:01:00+00:00",
        "completed_at": "2026-11-23T12:10:00+00:00",
        "run_ids": ["release_run"],
        "artifact_hashes": artifact_hashes,
        "python_version": approval["python_version"],
        "environment_lock_sha256": approval["environment_lock_sha256"],
        "experiment_module": approval["experiment_module"],
        "input_bindings": input_bindings,
    }


# ---------------------------------------------------------------------------
# Market and P2P
# ---------------------------------------------------------------------------


def test_valid_uniform_market_artifact():
    assert validate_market_artifact(_market(), expected_members=MEMBERS) == []


def test_aggregate_settlement_must_equal_trade_hours_price():
    artifact = _market()
    artifact["settlements"] = {
        "building_0": -999.0,
        "building_1": 999.0,
        "building_2": 0.0,
    }
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("does not match -trade x hours x price" in error for error in errors)


def test_exact_member_identity_rejected():
    artifact = _market()
    errors = validate_market_artifact(
        artifact, expected_members=("building_0", "building_1")
    )
    assert any("members do not match" in error for error in errors)


def test_missing_zero_trade_member_rejected_for_pool_market():
    artifact = _market()
    artifact["trades"].pop("building_2")
    artifact["settlements"].pop("building_2")
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("trades members" in error for error in errors)


def test_zero_trade_member_must_be_zero():
    artifact = _market()
    artifact["settlements"]["building_2"] = 0.01
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("zero-trade settlement" in error for error in errors)


def test_zero_volume_batch_must_clear_at_zero():
    artifact = _market()
    artifact.update(
        {
            "clearing_price": 0.2,
            "trades": {member: 0.0 for member in MEMBERS},
            "settlements": {member: 0.0 for member in MEMBERS},
            "total_volume_kwh": 0.0,
        }
    )
    artifact.pop("external_grid")
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("zero-volume market" in error for error in errors)


def test_market_volume_is_kw_times_hours():
    artifact = _market()
    artifact["total_volume_kwh"] = 2.0
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("total_volume_kwh" in error for error in errors)


def test_market_power_is_conserved():
    artifact = _market()
    artifact["trades"]["building_2"] = 1.0
    artifact["settlements"]["building_2"] = -0.05
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("conserve power" in error for error in errors)


def test_external_grid_residual_arithmetic_and_semantics():
    assert validate_market_artifact(_market(), expected_members=MEMBERS) == []
    artifact = _market()
    artifact["external_grid"]["members"]["building_0"]["grid_import_kw"] = 1.0
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("residual arithmetic" in error for error in errors)

    artifact = _market()
    artifact["external_grid"]["residual_pool_semantics"] = "pooled"
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("residual_pool_semantics" in error for error in errors)


def test_external_grid_member_identity_and_no_residual_pool():
    artifact = _market()
    artifact["external_grid"]["members"].pop("building_2")
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("external_grid members" in error for error in errors)

    artifact = _market()
    artifact["external_grid"]["residual_pool_kwh"] = 0.25
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("residual energy pool" in error for error in errors)


def test_external_grid_matched_quantity_must_equal_aggregate_trade():
    artifact = _market()
    artifact["external_grid"]["members"]["building_0"]["matched_p2p_import_kw"] = 3.0
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("matched_p2p_import_kw" in error for error in errors)


def test_valid_p2p_market_ledger():
    assert validate_market_artifact(_p2p_market(), expected_members=MEMBERS) == []


def test_p2p_zero_trade_member_may_be_omitted_only_for_active_set():
    artifact = _p2p_market()
    artifact["settlements"]["building_2"] = 0.0
    assert validate_market_artifact(artifact, expected_members=MEMBERS) == []
    artifact["settlements"].pop("building_1")
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("active P2P participants" in error for error in errors)


def test_duplicate_trade_id_rejected():
    artifact = _p2p_market()
    duplicate = copy.deepcopy(_bilateral_trade())
    duplicate["buyer_order_id"] = "order_1"
    artifact["bilateral_trades"].append(duplicate)
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("duplicate trade_id" in error for error in errors)


def test_overfilled_order_rejected():
    artifact = _p2p_market()
    artifact["orders"][0]["filled_quantity_kwh"] = 1.5
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("overfilled" in error for error in errors)


def test_filled_order_must_reconcile_to_trades():
    artifact = _p2p_market()
    artifact["orders"][0]["filled_quantity_kwh"] = 0.5
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("does not reconcile" in error for error in errors)


def test_filled_order_without_trade_rejected():
    artifact = _p2p_market()
    artifact["bilateral_trades"] = []
    artifact["orders"][1]["filled_quantity_kwh"] = 0.0
    artifact["orders"][1]["status"] = "pending"
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("has no bilateral trade" in error for error in errors)


def test_trade_price_outside_bid_ask_band_rejected():
    artifact = _p2p_market()
    artifact["bilateral_trades"][0]["price_per_kwh"] = 0.35
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("exceeds the buyer bid" in error for error in errors)


def test_nonuniform_trade_prices_rejected():
    artifact = _p2p_market()
    second = copy.deepcopy(_bilateral_trade())
    second.update(
        {
            "trade_id": "trade_2",
            "price_per_kwh": 0.21,
            "quantity_kwh": 0.0,
            "buyer_payment_usd": 0.0,
            "seller_revenue_usd": 0.0,
        }
    )
    artifact["bilateral_trades"].append(second)
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("not uniform" in error for error in errors)


def test_trade_price_must_equal_clearing_price():
    artifact = _p2p_market()
    artifact["clearing_price"] = 0.25
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("not uniform at clearing_price" in error for error in errors)


def test_p2p_aggregate_must_equal_bilateral_quantities():
    artifact = _p2p_market()
    artifact["trades"]["building_0"] = 8.0
    artifact["trades"]["building_1"] = -8.0
    artifact["settlements"] = {"building_0": -0.4, "building_1": 0.4}
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("bilateral quantities" in error for error in errors)


def test_p2p_settlement_sides_have_correct_signs():
    artifact = _p2p_market()
    artifact["settlements"] = {"building_0": 0.2, "building_1": -0.2}
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("does not match P2P" in error for error in errors)


def test_p2p_total_volume_must_equal_bilateral_volume():
    artifact = _p2p_market()
    artifact["total_volume_kwh"] = 2.0
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("does not equal bilateral trade volume" in error for error in errors)


def test_malformed_ledger_row_is_not_silently_dropped():
    artifact = _p2p_market()
    artifact["orders"].append("not-an-object")
    errors = validate_p2p_artifact(artifact, expected_members=MEMBERS)
    assert any("orders[2] must be an object" in error for error in errors)


def test_unmatched_p2p_energy_must_remain_on_external_grid():
    artifact = _p2p_market()
    artifact["orders"][0]["quantity_kwh"] = 2.0
    artifact["orders"][0]["status"] = "partial"
    external = artifact["external_grid"]["members"]["building_0"]
    external["baseline_import_kw"] = 8.0
    external["grid_import_kw"] = 4.0
    assert validate_market_artifact(artifact, expected_members=MEMBERS) == []

    external["baseline_import_kw"] = 4.0
    external["grid_import_kw"] = 0.0
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert any("does not retain unmatched P2P demand" in error for error in errors)
    assert any("must remain on the external grid" in error for error in errors)


@pytest.mark.parametrize(
    "artifact",
    [
        None,
        [],
        {"trades": "bad", "settlements": []},
        {"trades": {"building_0": "x"}, "settlements": {"building_0": None}},
        {"orders": [1], "trades": ["bad"]},
    ],
)
def test_bad_market_shapes_return_structured_errors(artifact):
    errors = validate_market_artifact(artifact, expected_members=MEMBERS)
    assert errors and all(isinstance(error, str) for error in errors)


# ---------------------------------------------------------------------------
# Settlement
# ---------------------------------------------------------------------------


def test_valid_settlement_artifact():
    assert (
        validate_settlement_artifact(
            _settlement(), market_results=[_market()], expected_members=MEMBERS
        )
        == []
    )


def test_member_and_global_settlement_identity():
    assert (
        validate_settlement_artifact(
            _settlement(), market_results=[_market()], expected_members=MEMBERS
        )
        == []
    )
    artifact = _settlement()
    artifact["building_settlements"].pop("building_2")
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("members do not match" in error for error in errors)

    artifact = _settlement()
    artifact["building_settlements"]["building_2"]["metadata"].pop("self_sufficiency")
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("self_sufficiency is required" in error for error in errors)


def test_settlement_net_sign_and_community_totals():
    assert (
        validate_settlement_artifact(
            _settlement(), market_results=[_market()], expected_members=MEMBERS
        )
        == []
    )
    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["net_settlement"] = 0.2
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("sign/cost identity" in error for error in errors)


def test_demand_charge_formula_mismatch_rejected():
    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["actual_demand_charge"] = 3.0
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("actual_demand_charge formula" in error for error in errors)


def test_savings_formula_mismatch_rejected():
    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["metadata"][
        "savings_vs_baseline"
    ] = 999.0
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("savings_vs_baseline formula" in error for error in errors)


def test_self_sufficiency_formula_and_cap():
    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["metadata"]["self_sufficiency"] = 0.9
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("self_sufficiency formula" in error for error in errors)

    artifact = _settlement()
    member = artifact["building_settlements"]["building_2"]
    member["total_community_import_kwh"] = 2.0
    member["total_bought_kwh"] = 2.0
    member["total_grid_import_kwh"] = 0.0
    member["metadata"]["self_sufficiency"] = 1.0
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    # Other aggregate identities fail, but the capped formula itself is valid.
    assert not any("self_sufficiency formula" in error for error in errors)


def test_interval_linkage_and_avg_price():
    assert (
        validate_settlement_artifact(
            _settlement(), market_results=[_market()], expected_members=MEMBERS
        )
        == []
    )
    artifact = _settlement()
    artifact["interval_results"][0]["avg_clearing_price"] = 0.9
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("avg_clearing_price" in error for error in errors)

    artifact = _settlement()
    artifact["interval_results"][0]["building_settlements"]["building_0"] = -0.4
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("does not match market settlements" in error for error in errors)


def test_interval_coverage_and_contiguity():
    artifact = _settlement()
    artifact["interval_results"][0]["end_timestep"] = 2
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("no matching market result" in error for error in errors)


def test_cost_basis_must_match_run():
    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["cost_basis"] = "lmp"
    errors = validate_settlement_artifact(
        artifact,
        market_results=[_market()],
        expected_members=MEMBERS,
        expected_cost_basis="tariff",
    )
    assert any("cost_basis does not match" in error for error in errors)


def test_energy_conservation_and_residual_subtraction():
    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["total_grid_import_kwh"] = 0.5
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("import residual" in error for error in errors)


def test_community_bought_sold_and_money_conservation():
    artifact = _settlement()
    artifact["building_settlements"]["building_1"]["total_community_export_kwh"] = 0.5
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("bought and sold" in error or "sold kWh" in error for error in errors)


def test_settlement_metadata_missing_fails_closed():
    artifact = _settlement()
    artifact["metadata"] = {}
    errors = validate_settlement_artifact(
        artifact,
        market_results=[_market()],
        expected_members=MEMBERS,
        timestep_minutes=15,
    )
    assert any("market_type" in error for error in errors)


def test_malformed_nested_settlement_returns_errors_not_exception():
    artifact = _settlement()
    artifact["building_settlements"]["building_0"] = {}
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert errors and all(isinstance(error, str) for error in errors)

    artifact = _settlement()
    artifact["building_settlements"]["building_0"]["metadata"] = []
    errors = validate_settlement_artifact(
        artifact, market_results=[_market()], expected_members=MEMBERS
    )
    assert any("metadata must be an object" in error for error in errors)


@pytest.mark.parametrize("artifact", [None, {}, {"building_settlements": []}])
def test_bad_settlement_shapes_return_errors(artifact):
    assert validate_settlement_artifact(artifact, market_results=[_market()])


# ---------------------------------------------------------------------------
# Result, manifest and release reconciliation
# ---------------------------------------------------------------------------


def test_runner_shaped_result_is_accepted_for_all_three_regimes():
    cases = [
        ("pool_tou", "tariff", "uniform_price"),
        ("lmp", "lmp", "lmp"),
        ("p2p", "tariff", "p2p"),
    ]
    for regime, cost_basis, market_type in cases:
        result = _result()
        result["pricing_regime"] = regime
        result["cost_basis"] = cost_basis
        result["energy_sharing"]["market_type"] = market_type
        result["energy_sharing"].pop("pricing_regime", None)
        assert (
            validate_result_artifact(
                result,
                expected_market_type=market_type,
                expected_commit=COMMIT,
            )
            == []
        ), regime


def test_nested_pricing_regime_is_rejected():
    result = _result()
    result["energy_sharing"]["pricing_regime"] = "tariff"
    errors = validate_result_artifact(result)
    assert any("must be at the result root" in error for error in errors)


def test_wrong_root_regime_rejected():
    result = _result()
    result["pricing_regime"] = "lmp"
    errors = validate_result_artifact(result)
    assert any("cost_basis does not match" in error for error in errors)
    assert any("market_type does not match" in error for error in errors)


def test_expected_pricing_regime_is_bound():
    result = _result()
    assert validate_result_artifact(result, expected_pricing_regime="pool_tou") == []
    errors = validate_result_artifact(result, expected_pricing_regime="lmp")
    assert any(
        "pricing_regime does not match the release phase" in error for error in errors
    )


def test_result_release_fields_are_mandatory():
    for field in RELEASE_IDENTITY_FIELDS:
        result = _result()
        result.pop(field)
        errors = validate_result_artifact(result)
        assert any(f"result.{field} is required" in error for error in errors)


def test_manifest_release_fields_are_mandatory_and_exact():
    assert validate_result_artifact(_result(), manifest=_manifest()) == []
    manifest = _manifest()
    manifest.pop("scenario_config_sha256")
    errors = validate_result_artifact(_result(), manifest=manifest)
    assert any(
        "manifest.scenario_config_sha256 is required" in error for error in errors
    )

    manifest = _manifest()
    manifest["random_seed"] = 7
    errors = validate_result_artifact(_result(), manifest=manifest)
    assert any(
        "manifest.random_seed does not match result" in error for error in errors
    )


def test_manifest_must_be_clean_and_match_commit():
    manifest = _manifest()
    manifest["git_dirty"] = True
    errors = validate_result_artifact(_result(), manifest=manifest)
    assert any("git_dirty" in error for error in errors)

    manifest = _manifest()
    manifest["git_commit"] = "0" * 40
    errors = validate_result_artifact(
        _result(), manifest=manifest, expected_commit=COMMIT
    )
    assert any("manifest.git_commit does not match" in error for error in errors)


def test_manifest_environment_fields_are_required():
    manifest = _manifest()
    manifest.pop("python")
    errors = validate_result_artifact(_result(), manifest=manifest)
    assert any("manifest.python" in error for error in errors)

    manifest = _manifest()
    manifest["timestep_minutes"] = 2**53
    errors = validate_result_artifact(_result(), manifest=manifest)
    assert any("manifest.timestep_minutes" in error for error in errors)


def test_result_provenance_must_match_reviewed_commit():
    result = _result()
    result["git_commit"] = "1" * 40
    errors = validate_result_artifact(result, expected_commit=COMMIT)
    assert any("result.git_commit does not match" in error for error in errors)


def test_result_settlement_identity_mismatch_rejected():
    settlement = _settlement()
    settlement["building_settlements"]["building_0"]["net_settlement"] = -0.1
    errors = validate_result_artifact(_result(), settlement=settlement)
    assert any("does not match settlement" in error for error in errors)

    settlement = _settlement()
    settlement["run_id"] = "another_run"
    errors = validate_result_artifact(_result(), settlement=settlement)
    assert any("settlement run_id does not match result" in error for error in errors)


def test_result_member_sums_are_enforced():
    result = _result()
    result["energy_sharing"]["total_savings_vs_baseline"] = 999.0
    errors = validate_result_artifact(result)
    assert any("does not equal its member sum" in error for error in errors)


def test_malformed_result_nested_data_returns_errors_not_exception():
    result = _result()
    result["energy_sharing"]["per_member"]["building_0"] = {}
    errors = validate_result_artifact(result)
    assert errors and all(isinstance(error, str) for error in errors)

    result = _result()
    result["energy_sharing"] = []
    errors = validate_result_artifact(result)
    assert any("energy_sharing must be an object" in error for error in errors)


def test_reconcile_release_artifacts_positive():
    assert (
        reconcile_release_artifacts(
            _result(),
            _manifest(),
            _settlement(),
            [_market()],
            expected_members=MEMBERS,
            expected_market_type="uniform_price",
            expected_commit=COMMIT,
            expected_python_version="3.11.17",
        )
        == []
    )


def test_reconcile_accepts_bundle_and_does_not_raise_on_nested_garbage():
    bundle = {
        "result": _result(),
        "manifest": _manifest(),
        "settlement": _settlement(),
        "market_results": [_market()],
    }
    assert reconcile_release_artifacts(bundle) == []
    broken = copy.deepcopy(bundle)
    broken["settlement"]["building_settlements"]["building_0"] = {}
    errors = reconcile_release_artifacts(broken)
    assert errors and all(isinstance(error, str) for error in errors)
    assert not any("failed closed" in error for error in errors)

    broken = copy.deepcopy(bundle)
    broken["manifest"] = []
    assert reconcile_release_artifacts(broken)


def test_reconcile_requires_every_companion():
    assert any(
        "manifest artifact is required" in error
        for error in reconcile_release_artifacts(
            _result(), None, _settlement(), [_market()]
        )
    )


def test_reconcile_requires_release_identity_in_both_documents():
    result = _result()
    result.pop("git_commit")
    errors = reconcile_release_artifacts(
        result, _manifest(), _settlement(), [_market()]
    )
    assert any("result.git_commit is required for release" in error for error in errors)


# ---------------------------------------------------------------------------
# Approval and receipt contract
# ---------------------------------------------------------------------------


def test_valid_approval_schema_outside_checkout(tmp_path):
    checkout = tmp_path / "checkout"
    approval = _approval(tmp_path)
    assert approval_schema_errors(approval, checkout_root=checkout) == []


def test_approval_output_must_be_absolute_and_outside_checkout(tmp_path):
    approval = _approval(tmp_path)
    approval["output_dir"] = "relative/output"
    assert any(
        "must be absolute" in error for error in approval_schema_errors(approval)
    )

    checkout = tmp_path / "checkout"
    approval = _approval(tmp_path)
    approval["output_dir"] = str(checkout / "runs" / "main")
    assert any(
        "outside the checkout" in error
        for error in approval_schema_errors(approval, checkout_root=checkout)
    )


def test_approval_time_must_be_timezone_aware(tmp_path):
    approval = _approval(tmp_path)
    approval["approved_at"] = "2026-11-23T12:00:00"
    assert any("timezone-aware" in error for error in approval_schema_errors(approval))


def test_approval_policy_values_are_exact(tmp_path):
    approval = _approval(tmp_path)
    approval["max_steps"] = 169
    approval["retries"] = 1
    approval["python_version"] = "3.12.0"
    errors = approval_schema_errors(approval)
    assert any("max_steps" in error for error in errors)
    assert any("retries" in error for error in errors)
    assert any("python_version" in error for error in errors)


def test_approval_extra_keys_rejected(tmp_path):
    approval = _approval(tmp_path)
    approval["unexpected"] = True
    errors = approval_schema_errors(approval)
    assert any("unexpected keys" in error for error in errors)


def test_approval_requires_experiment_module_and_input_bindings(tmp_path):
    approval = _approval(tmp_path)
    approval.pop("experiment_module")
    approval.pop("input_bindings")
    errors = approval_schema_errors(approval)
    assert any("experiment_module is required" in error for error in errors)
    assert any("input_bindings is required" in error for error in errors)


def test_approval_input_bindings_are_exact(tmp_path):
    approval = _approval(tmp_path)
    approval["input_bindings"][CONFIG_INPUT_KEY]["unexpected"] = True
    errors = approval_schema_errors(approval)
    assert any("must contain exactly path and sha256" in error for error in errors)


def test_approval_identity_binds_launch_inputs(tmp_path):
    approval = _approval(tmp_path)
    expected = {
        "experiment_module": approval["experiment_module"],
        "input_bindings": approval["input_bindings"],
    }
    assert approval_identity_errors(approval, expected) == []

    expected["experiment_module"] = "experiments.other"
    expected["input_bindings"] = copy.deepcopy(approval["input_bindings"])
    expected["input_bindings"][CONFIG_INPUT_KEY]["sha256"] = "f" * 64
    errors = approval_identity_errors(approval, expected)
    assert any("experiment_module does not match" in error for error in errors)
    assert any(
        "input_bindings" in error and "does not match" in error for error in errors
    )


def test_fallback_approval_keyed_by_plan_not_phase(tmp_path):
    approval = _approval(tmp_path)
    approval["fallback_approved"] = True
    assert any(
        "only allowed for fallback plan" in error
        for error in approval_schema_errors(approval)
    )

    approval = _approval(tmp_path, phase="fallback")
    assert not any("fallback" in error for error in approval_schema_errors(approval))

    approval = _approval(tmp_path, plan="fallback")
    approval["fallback_approved"] = False
    assert any(
        "must be true for fallback plan" in error
        for error in approval_schema_errors(approval)
    )


def test_approval_identity_must_match_invocation(tmp_path):
    approval = _approval(tmp_path)
    expected = {
        "approval_id": approval["approval_id"],
        "reviewed_commit": COMMIT,
        "plan": "primary",
        "phase": "main",
        "subset": "subset_a",
        "plan_id": approval["plan_id"],
        "inventory_sha256": INVENTORY_DIGEST,
        "output_dir": approval["output_dir"],
    }
    assert approval_identity_errors(approval, expected) == []
    expected["subset"] = "subset_b"
    assert any(
        "does not match" in error
        for error in approval_identity_errors(approval, expected)
    )


def test_approval_file_read_hashes_exact_bytes_once(tmp_path):
    approval = _approval(tmp_path)
    path = tmp_path / "approval.json"
    raw = json.dumps(approval, indent=2).encode("utf-8")
    path.write_bytes(raw)
    payload, digest = read_approval(path)
    assert payload == approval
    assert digest == __import__("hashlib").sha256(raw).hexdigest()


def test_approval_path_is_outside_checkout_and_safe(tmp_path):
    checkout = tmp_path / "checkout"
    root = tmp_path / "approval-root"
    path = approval_path(
        "primary",
        "main",
        "subset_a",
        "approval_1",
        approval_root=root,
        checkout_root=checkout,
    )
    assert path.endswith(".json")
    assert str(root).lower() in path
    with pytest.raises(ValueError):
        approval_path(
            "primary",
            "main",
            "../escape",
            "approval",
            approval_root=root,
            checkout_root=checkout,
        )
    with pytest.raises(ValueError):
        approval_path(
            "primary",
            "main",
            "subset",
            "approval",
            approval_root=checkout / "approvals",
            checkout_root=checkout,
        )


def test_valid_receipt_binds_its_own_approval(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    assert (
        receipt_errors(receipt, approval=approval, approval_sha256=APPROVAL_DIGEST)
        == []
    )


def test_receipt_requires_approval_and_fails_closed_without_it(tmp_path):
    receipt = _receipt(tmp_path, _approval(tmp_path))
    errors = receipt_errors(receipt)
    assert any("approval record is required" in error for error in errors)


def test_receipt_approval_must_bind_its_own_invocation(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["subset"] = "subset_b"
    errors = receipt_errors(receipt, approval=approval)
    assert any("approval.subset does not match" in error for error in errors)


def test_receipt_approval_digest_mismatch_rejected(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["approval_file_sha256"] = "f" * 64
    errors = receipt_errors(receipt, approval=approval, approval_sha256=APPROVAL_DIGEST)
    assert any("does not match the approval file" in error for error in errors)


def test_main_and_audit_receipts_validate_against_separate_approvals(tmp_path):
    main = _receipt(tmp_path, _approval(tmp_path))
    main_approval = _approval(tmp_path)
    assert (
        receipt_errors(main, approval=main_approval, approval_sha256=APPROVAL_DIGEST)
        == []
    )

    audit_approval = _approval(
        tmp_path,
        phase="d_audit",
        subset="audit_subset",
        approval_id="approval_audit",
    )
    audit = _receipt(
        tmp_path,
        audit_approval,
        phase="d_audit",
        subset="audit_subset",
        invocation="primary:d_audit:audit_subset",
    )
    assert (
        receipt_errors(audit, approval=audit_approval, approval_sha256=APPROVAL_DIGEST)
        == []
    )
    # The same audit receipt must not validate against the main approval.
    errors = receipt_errors(main, approval=audit_approval)
    assert any("approval.phase does not match" in error for error in errors)


def test_receipt_requires_completed_state_and_valid_times(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["status"] = "running"
    receipt["completed_at"] = "2026-11-23T12:10:00"
    errors = receipt_errors(receipt, approval=approval)
    assert any("status must be 'completed'" in error for error in errors)
    assert any("timezone-aware" in error for error in errors)


def test_receipt_artifact_hashes_are_mandatory(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["artifact_hashes"] = {}
    errors = receipt_errors(receipt, approval=approval)
    assert any(
        "artifact_hashes must be a non-empty object" in error for error in errors
    )


def test_receipt_config_policy_and_run_bindings_are_checked(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["config_sha256"] = "not-a-digest"
    receipt["policy_path"] = "relative/policy.yaml"
    receipt["run_ids"] = ["release_run", "release_run"]
    errors = receipt_errors(receipt, approval=approval)
    assert any("receipt.config_sha256" in error for error in errors)
    assert any("receipt.policy_path must be absolute" in error for error in errors)
    assert any("run_ids must not contain duplicates" in error for error in errors)


def test_receipt_extra_keys_rejected(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["unexpected"] = True
    errors = receipt_errors(receipt, approval=approval)
    assert any("unexpected keys" in error for error in errors)


def test_receipt_requires_python_version_and_environment_lock(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt.pop("python_version")
    receipt.pop("environment_lock_sha256")
    errors = receipt_errors(receipt, approval=approval)
    assert any("receipt.python_version is required" in error for error in errors)
    assert any(
        "receipt.environment_lock_sha256 is required" in error for error in errors
    )


def test_receipt_invocation_id_must_be_canonical(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["invocation_id"] = "self-declared"
    errors = receipt_errors(receipt, approval=approval)
    assert any("canonical plan:phase:subset" in error for error in errors)


def test_receipt_launch_inputs_must_match_approval(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["experiment_module"] = "experiments.other"
    receipt["input_bindings"][CONFIG_INPUT_KEY]["sha256"] = "f" * 64
    errors = receipt_errors(receipt, approval=approval)
    assert any("experiment_module does not match approval" in error for error in errors)
    assert any(
        "input_bindings" in error and "does not match approval" in error
        for error in errors
    )


def test_receipt_input_bindings_must_be_in_artifact_hashes(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["artifact_hashes"].pop(CONFIG_INPUT_KEY)
    errors = receipt_errors(receipt, approval=approval)
    assert any(
        f"input binding '{CONFIG_INPUT_KEY}' is missing" in error for error in errors
    )


def test_receipt_config_and_policy_pairs_match_one_bound_input(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    receipt["config_sha256"] = approval["input_bindings"][POLICY_INPUT_KEY]["sha256"]
    errors = receipt_errors(receipt, approval=approval)
    assert any(
        "config_path and receipt.config_sha256 must match the same" in error
        for error in errors
    )

    receipt = _receipt(tmp_path, approval)
    receipt["policy_sha256"] = approval["input_bindings"][CONFIG_INPUT_KEY]["sha256"]
    errors = receipt_errors(receipt, approval=approval)
    assert any(
        "policy_path and receipt.policy_sha256 must match the same" in error
        for error in errors
    )


def test_artifact_set_requires_matching_completed_receipt(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    artifact_set = {
        "invocation_id": receipt["invocation_id"],
        "phase": receipt["phase"],
        "subset": receipt["subset"],
        "plan_id": receipt["plan_id"],
        "reviewed_commit": receipt["reviewed_commit"],
        "run_ids": receipt["run_ids"],
        "artifacts": dict(receipt["artifact_hashes"]),
        "receipt": receipt,
    }
    assert (
        artifact_set_errors(
            artifact_set,
            approval=approval,
            approval_sha256=APPROVAL_DIGEST,
            expected_artifacts=tuple(receipt["artifact_hashes"]),
        )
        == []
    )

    artifact_set.pop("receipt")
    errors = artifact_set_errors(
        artifact_set, approval=approval, approval_sha256=APPROVAL_DIGEST
    )
    assert any("no matching completed receipt" in error for error in errors)


def test_artifact_set_digest_and_coverage_mismatch_rejected(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    artifact_set = {
        "artifacts": {
            "result.json": "f" * 64,
            "manifest.json": ARTIFACT_DIGEST,
            "extra.json": ARTIFACT_DIGEST,
        },
        "receipt": receipt,
    }
    errors = artifact_set_errors(
        artifact_set,
        approval=approval,
        approval_sha256=APPROVAL_DIGEST,
        expected_artifacts=("result.json", "manifest.json"),
    )
    assert any("result.json digest does not match" in error for error in errors)
    assert any("extra.json is not in the expected set" in error for error in errors)


def test_artifact_set_missing_artifact_is_incomplete(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    artifact_set = {
        "artifacts": {"result.json": ARTIFACT_DIGEST},
        "receipt": receipt,
    }
    errors = artifact_set_errors(
        artifact_set, approval=approval, approval_sha256=APPROVAL_DIGEST
    )
    assert any("manifest.json is missing" in error for error in errors)


def test_artifact_set_identity_mismatch_rejected(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    artifact_set = {
        "invocation_id": "another_invocation",
        "artifacts": dict(receipt["artifact_hashes"]),
        "receipt": receipt,
    }
    errors = artifact_set_errors(
        artifact_set, approval=approval, approval_sha256=APPROVAL_DIGEST
    )
    assert any("invocation_id does not match" in error for error in errors)


def test_artifact_set_requires_exact_produced_companions(tmp_path):
    approval = _approval(tmp_path)
    receipt = _receipt(tmp_path, approval)
    companions = (
        "trajectories.jsonl",
        "market_results.jsonl",
        "settlement_result.json",
    )
    for name in companions:
        receipt["artifact_hashes"][name] = ARTIFACT_DIGEST
    artifact_set = {
        "artifacts": dict(receipt["artifact_hashes"]),
        "receipt": receipt,
    }
    assert (
        artifact_set_errors(
            artifact_set,
            approval=approval,
            approval_sha256=APPROVAL_DIGEST,
            expected_artifacts=tuple(receipt["artifact_hashes"]),
        )
        == []
    )

    errors = artifact_set_errors(
        artifact_set,
        approval=approval,
        approval_sha256=APPROVAL_DIGEST,
        expected_artifacts=tuple(
            name for name in receipt["artifact_hashes"] if name not in companions
        ),
    )
    assert any("is not in the expected set" in error for error in errors)

    artifact_set["artifacts"]["extra.json"] = ARTIFACT_DIGEST
    errors = artifact_set_errors(
        artifact_set,
        approval=approval,
        approval_sha256=APPROVAL_DIGEST,
        expected_artifacts=tuple(receipt["artifact_hashes"]),
    )
    assert any("extra.json has no receipt binding" in error for error in errors)


def test_malformed_mixed_keys_return_structured_errors(tmp_path):
    approval = _approval(tmp_path)
    approval[7] = "unexpected"
    approval["input_bindings"][9] = {
        "path": str(tmp_path / "bad"),
        "sha256": CONFIG_DIGEST,
    }
    errors = approval_schema_errors(approval)
    assert errors and all(isinstance(error, str) for error in errors)

    receipt = _receipt(tmp_path, _approval(tmp_path))
    receipt[7] = "unexpected"
    errors = receipt_errors(receipt, approval=_approval(tmp_path))
    assert errors and all(isinstance(error, str) for error in errors)

    artifact_set = {
        "artifacts": {7: ARTIFACT_DIGEST},
        "receipt": receipt,
    }
    errors = artifact_set_errors(
        artifact_set,
        approval=_approval(tmp_path),
        approval_sha256=APPROVAL_DIGEST,
        expected_artifacts=("result.json", 7),
    )
    assert errors and all(isinstance(error, str) for error in errors)


@pytest.mark.parametrize(
    "callback",
    [
        lambda: approval_schema_errors(None),
        lambda: approval_identity_errors(None, None),
        lambda: receipt_errors(None),
        lambda: artifact_set_errors(None),
    ],
)
def test_malformed_contract_inputs_are_structured(callback):
    errors = callback()
    assert errors and all(isinstance(error, str) for error in errors)
