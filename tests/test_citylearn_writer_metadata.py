"""CityLearn 3.8.1 writer metadata contract."""

from types import SimpleNamespace

import pytest

from experiments.run_experiment import _citylearn_manifest_metadata, _citylearn_version


def _storage(name):
    return {
        "name": name,
        "electrical_storage": {
            "one_way_efficiency": 0.9,
            "loss_coefficient": 0.009,
            "step_loss_fraction": 0.002253422,
        },
        "cooling_storage": {
            "one_way_efficiency": 0.95,
            "loss_coefficient": 0.001,
            "step_loss_fraction": 0.001,
        },
        "heating_storage": {
            "one_way_efficiency": 0.95,
            "loss_coefficient": 0.001,
            "step_loss_fraction": 0.001,
        },
        "dhw_storage": {
            "one_way_efficiency": 0.95,
            "loss_coefficient": 0.001,
            "step_loss_fraction": 0.001,
        },
    }


def _adapter():
    reward = SimpleNamespace(version=2)
    env = SimpleNamespace(
        reward_function=reward,
        get_metadata=lambda: {
            "physics_version": 2,
            "baseline_version": "2",
            "random_stream_version": "v2",
            "reward_function": "Electric_Vehicles_Reward_Function",
            "community_market": {"settlement_version": 2},
            "temporal_reproducibility": {
                "storage_loss_coefficient": "fraction_per_hour",
                "storage_step_loss_fraction": "fraction_per_control_step",
            },
            "buildings": [_storage("building_0")],
        },
    )
    return SimpleNamespace(env=env)


def test_manifest_metadata_uses_current_versions_and_storage_keys():
    metadata = _citylearn_manifest_metadata(_adapter())

    for key in (
        "physics_version",
        "baseline_version",
        "random_stream_version",
        "reward_version",
        "settlement_version",
    ):
        assert metadata[key] == 2
        assert type(metadata[key]) is int

    battery = metadata["device_metadata"]["building_0"]["electrical_storage"]
    assert battery["one_way_efficiency"] == 0.9
    assert battery["loss_coefficient"] == 0.009
    assert battery["step_loss_fraction"] == 0.002253422
    assert "round_trip_efficiency" not in battery
    assert metadata["storage_loss_units"] == {
        "loss_coefficient": "fraction_per_hour",
        "step_loss_fraction": "fraction_per_control_step",
    }


@pytest.mark.parametrize("value", [2.0, True, 1, "1", "two", None])
def test_version_writer_rejects_non_current_or_non_integer_values(value):
    with pytest.raises(ValueError, match="must be integer 2"):
        _citylearn_version(value, "physics_version")


def test_per_building_reward_version_is_unambiguous():
    adapter = _adapter()
    member = SimpleNamespace(version=2)
    adapter.env.reward_function = SimpleNamespace(
        reward_functions={"building_0": member}
    )

    assert _citylearn_manifest_metadata(adapter)["reward_version"] == 2


def test_unversioned_reward_class_records_the_release_reward_contract():
    """CityLearn 3.8.1's unversioned reward classes must still write a manifest.

    ``IndependentSACReward`` (the non-EV dataset's reward) takes no version
    argument, so the live reward exposes no ``version`` attribute. Before
    2026-12-06 the writer raised on those runs and stopped the P1
    scenario-authoring leg before its simulation step - a writer defect, not
    a model result. The class name and the release's reward contract version
    are both recorded, so the manifest pins the class AND the contract.
    """
    adapter = _adapter()
    adapter.env.reward_function = SimpleNamespace()
    base_metadata = adapter.env.get_metadata()

    def metadata_with_independent_sac():
        return {**base_metadata, "reward_function": "IndependentSACReward"}

    adapter.env.get_metadata = metadata_with_independent_sac

    metadata = _citylearn_manifest_metadata(adapter)

    assert metadata["reward_version"] == 2
    assert type(metadata["reward_version"]) is int
    assert metadata["reward_function"] == "IndependentSACReward"


def test_mixed_per_building_reward_versions_are_rejected():
    adapter = _adapter()
    adapter.env.reward_function = SimpleNamespace(
        reward_functions={
            "building_0": SimpleNamespace(version=2),
            "building_1": SimpleNamespace(),
        }
    )

    with pytest.raises(ValueError, match="ambiguous"):
        _citylearn_manifest_metadata(adapter)
