"""Regression tests for P2P per-timestep order expiry.

Before the fix, unfilled offers remained eligible in later timesteps. That
allowed self-matches and cross-time matches, and the recorded gross bilateral
volume disagreed with the net per-member trade vector and the three energy
accounting bases. These tests pin the defect and the same-step behavior that
must remain unchanged.
"""

import pytest

from src.coordination.p2p import P2PMatchingEngine, P2POrderSide


def test_stale_offer_cannot_self_match():
    """A building cannot match its own offer from an earlier timestep."""
    engine = P2PMatchingEngine()
    engine.add_order("b0", P2POrderSide.BUY, 0.20, 4.0, 0)
    assert engine.clear_batch(0).trades == []

    engine.add_order("b0", P2POrderSide.SELL, 0.10, 4.0, 1)
    result = engine.clear_batch(1)

    assert result.trades == []
    assert result.total_volume_kwh == 0.0


def test_stale_offer_cannot_match_a_later_offer():
    """An offer cannot clear against a counterparty that arrives later."""
    engine = P2PMatchingEngine()
    engine.add_order("b0", P2POrderSide.BUY, 0.20, 3.0, 0)
    assert engine.clear_batch(0).trades == []

    engine.add_order("b1", P2POrderSide.SELL, 0.10, 3.0, 1)
    result = engine.clear_batch(1)

    assert result.trades == []
    assert result.total_volume_kwh == 0.0


def test_partial_fill_remainder_is_dropped_at_the_batch_boundary():
    """An expired partial remainder leaves the book and unmatched report."""
    engine = P2PMatchingEngine()
    engine.add_order("b0", P2POrderSide.BUY, 0.20, 5.0, 0)
    engine.add_order("b1", P2POrderSide.SELL, 0.10, 2.0, 0)
    first = engine.clear_batch(0)
    assert len(first.trades) == 1
    assert first.trades[0].quantity_kwh == pytest.approx(2.0)
    assert [o.order_id for o in engine.buy_orders] == ["order_1"]
    assert engine.sell_orders == []

    engine.add_order("b1", P2POrderSide.SELL, 0.10, 1.0, 1)
    second = engine.clear_batch(1)

    assert second.trades == []
    assert second.total_volume_kwh == 0.0
    assert engine.buy_orders == []
    assert [o.order_id for o in engine.sell_orders] == ["order_3"]
    assert [o.order_id for o in second.unmatched_orders] == ["order_3"]


def test_unfilled_pending_offer_is_dropped_at_the_batch_boundary():
    """An unfilled PENDING offer is not retained in the next batch."""
    engine = P2PMatchingEngine()
    engine.add_order("b0", P2POrderSide.BUY, 0.20, 5.0, 0)
    assert engine.clear_batch(0).trades == []
    assert [o.order_id for o in engine.buy_orders] == ["order_1"]

    second = engine.clear_batch(1)

    assert engine.buy_orders == []
    assert second.unmatched_orders == []


def test_same_step_volume_matches_net_trades():
    """Gross volume equals the release contract's net-trade identity."""
    engine = P2PMatchingEngine()
    engine.add_order("b0", P2POrderSide.BUY, 0.30, 6.0, 0)
    engine.add_order("b1", P2POrderSide.BUY, 0.25, 4.0, 0)
    engine.add_order("s0", P2POrderSide.SELL, 0.10, 5.0, 0)
    engine.add_order("s1", P2POrderSide.SELL, 0.12, 7.0, 0)

    result = engine.clear_batch(0)
    net = {}
    for trade in result.trades:
        net[trade.buyer_id] = net.get(trade.buyer_id, 0.0) + trade.quantity_kwh
        net[trade.seller_id] = net.get(trade.seller_id, 0.0) - trade.quantity_kwh

    expected = sum(abs(value) for value in net.values()) / 2.0
    assert result.total_volume_kwh == pytest.approx(expected, abs=1e-9)


def test_expiry_does_not_change_same_step_matching():
    """Per-step expiry leaves ordinary same-step matching unchanged."""
    engine = P2PMatchingEngine()
    engine.add_order("b0", P2POrderSide.BUY, 0.30, 8.0, 0)
    engine.add_order("b1", P2POrderSide.BUY, 0.25, 5.0, 0)
    engine.add_order("b2", P2POrderSide.SELL, 0.10, 6.0, 0)
    engine.add_order("b3", P2POrderSide.SELL, 0.12, 7.0, 0)

    result = engine.clear_batch(0)

    assert len(result.trades) == 3
    assert result.total_volume_kwh == pytest.approx(13.0)
    assert sum(t.quantity_kwh for t in result.trades) == pytest.approx(13.0)
    sides = {}
    for trade in result.trades:
        sides.setdefault(trade.buyer_id, set()).add("buy")
        sides.setdefault(trade.seller_id, set()).add("sell")
    assert all(len(roles) == 1 for roles in sides.values())
