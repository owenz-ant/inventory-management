"""
Tests for restocking endpoints:
  GET  /api/restock/recommendations
  POST /api/restock-orders
  GET  /api/restock-orders

Restock orders live in process memory and are shared across tests, so every
test here uses before/after deltas or pattern checks rather than absolute counts.
"""
import re
from datetime import datetime, timedelta

import pytest


ORDER_NUMBER_RE = re.compile(r"^RST-2025-\d{4}$")


def _post_order(client, warehouse="London", quantity=100, unit_price=8.25, budget=5000):
    payload = {
        "budget": budget,
        "warehouse": warehouse,
        "items": [
            {"sku": "FLT-405", "name": "Oil Filter Cartridge", "quantity": quantity, "unit_price": unit_price}
        ],
    }
    if warehouse is None:
        payload.pop("warehouse")
    return client.post("/api/restock-orders", json=payload)


class TestRestockRecommendationEndpoints:
    """Test suite for GET /api/restock/recommendations."""

    def test_get_recommendations_structure(self, client):
        response = client.get("/api/restock/recommendations?budget=25000")
        assert response.status_code == 200
        data = response.json()
        for key in ["budget", "total_cost", "remaining_budget", "items", "skipped"]:
            assert key in data
        assert isinstance(data["items"], list)
        assert isinstance(data["skipped"], list)
        assert len(data["items"]) > 0
        item = data["items"][0]
        for key in [
            "sku", "name", "unit_cost", "quantity_on_hand", "forecasted_demand",
            "shortage", "recommended_quantity", "line_total", "trend", "fully_covered",
        ]:
            assert key in item

    def test_recommendations_total_within_budget(self, client):
        budget = 25000
        data = client.get(f"/api/restock/recommendations?budget={budget}").json()
        assert data["total_cost"] <= budget + 0.01
        assert abs(budget - data["total_cost"] - data["remaining_budget"]) < 0.01
        for item in data["items"]:
            assert item["recommended_quantity"] > 0
            assert item["recommended_quantity"] <= item["shortage"]
            assert abs(item["line_total"] - item["recommended_quantity"] * item["unit_cost"]) < 0.01
        assert abs(sum(i["line_total"] for i in data["items"]) - data["total_cost"]) < 0.01

    def test_recommendations_zero_budget(self, client):
        data = client.get("/api/restock/recommendations?budget=0").json()
        assert data["items"] == []
        assert data["total_cost"] == 0
        assert data["remaining_budget"] == 0
        # Every candidate with a shortage is reported as unaffordable
        assert any(s["reason"] == "insufficient_budget" for s in data["skipped"])

    def test_recommendations_greedy_order_by_shortage(self, client):
        data = client.get("/api/restock/recommendations?budget=1000000").json()
        shortages = [i["shortage"] for i in data["items"]]
        assert shortages == sorted(shortages, reverse=True)
        assert all(i["fully_covered"] for i in data["items"])
        # Cross-check shortage against /api/demand and /api/inventory
        demand = {d["item_sku"]: d for d in client.get("/api/demand").json()}
        inventory = client.get("/api/inventory").json()
        for item in data["items"]:
            on_hand = sum(i["quantity_on_hand"] for i in inventory if i["sku"] == item["sku"])
            expected = max(0, demand[item["sku"]]["forecasted_demand"] - on_hand)
            assert item["shortage"] == expected
            assert item["quantity_on_hand"] == on_hand

    def test_recommendations_partial_last_item(self, client):
        data = client.get("/api/restock/recommendations?budget=100").json()
        partial = [i for i in data["items"] if not i["fully_covered"]]
        assert len(partial) <= 1
        if partial:
            assert data["items"][-1]["fully_covered"] is False

    def test_recommendations_warehouse_filter(self, client):
        # PSU-501 is stocked only in San Francisco (420 on hand, forecast 252)
        no_filter = client.get("/api/restock/recommendations?budget=100000").json()
        assert "PSU-501" not in [i["sku"] for i in no_filter["items"]]
        skipped = {s["sku"]: s["reason"] for s in no_filter["skipped"]}
        assert skipped.get("PSU-501") == "no_shortage"

        tokyo = client.get("/api/restock/recommendations?budget=100000&warehouse=Tokyo").json()
        psu = next(i for i in tokyo["items"] if i["sku"] == "PSU-501")
        assert psu["quantity_on_hand"] == 0
        assert psu["shortage"] == 252
        assert psu["warehouse"] == "Tokyo"
        assert tokyo["warehouse"] == "Tokyo"

    def test_recommendations_category_filter(self, client):
        data = client.get("/api/restock/recommendations?budget=100000&category=sensors").json()
        assert len(data["items"]) > 0
        for item in data["items"]:
            assert item["category"].lower() == "sensors"

    def test_recommendations_all_filters_are_ignored(self, client):
        base = client.get("/api/restock/recommendations?budget=25000").json()
        with_all = client.get("/api/restock/recommendations?budget=25000&warehouse=all&category=all").json()
        assert [i["sku"] for i in base["items"]] == [i["sku"] for i in with_all["items"]]

    def test_recommendations_negative_budget(self, client):
        response = client.get("/api/restock/recommendations?budget=-5")
        assert response.status_code == 422

    def test_recommendations_missing_budget(self, client):
        response = client.get("/api/restock/recommendations")
        assert response.status_code == 422

    def test_demand_forecasts_have_unit_cost(self, client):
        for forecast in client.get("/api/demand").json():
            assert forecast["unit_cost"] is not None
            assert forecast["unit_cost"] > 0


class TestRestockOrderEndpoints:
    """Test suite for POST/GET /api/restock-orders."""

    def test_create_restock_order(self, client):
        response = _post_order(client, warehouse="London", quantity=100, unit_price=8.25)
        assert response.status_code == 201
        data = response.json()
        assert "id" in data
        assert ORDER_NUMBER_RE.match(data["order_number"])
        assert data["status"] == "Submitted"
        assert data["warehouse"] == "London"
        assert abs(data["total_value"] - 825.0) < 0.01
        assert len(data["items"]) == 1
        assert data["items"][0]["sku"] == "FLT-405"

    @pytest.mark.parametrize(
        "warehouse,expected_lead",
        [("San Francisco", 5), ("London", 10), ("Tokyo", 14), ("all", 5), (None, 5)],
    )
    def test_create_restock_order_lead_time_by_warehouse(self, client, warehouse, expected_lead):
        data = _post_order(client, warehouse=warehouse).json()
        assert data["lead_time_days"] == expected_lead
        order_date = datetime.fromisoformat(data["order_date"])
        expected_delivery = datetime.fromisoformat(data["expected_delivery"])
        assert expected_delivery - order_date == timedelta(days=expected_lead)
        if warehouse in (None, "all"):
            assert data["warehouse"] == "San Francisco"

    def test_create_restock_order_empty_items(self, client):
        response = client.post("/api/restock-orders", json={"budget": 5000, "items": []})
        assert response.status_code == 422

    def test_create_restock_order_zero_quantity(self, client):
        response = _post_order(client, quantity=0)
        assert response.status_code == 422

    def test_create_restock_order_negative_budget(self, client):
        response = _post_order(client, budget=-1)
        assert response.status_code == 422

    def test_get_restock_orders_lists_created_newest_first(self, client):
        before = client.get("/api/restock-orders").json()
        created = _post_order(client, warehouse="Tokyo").json()
        after = client.get("/api/restock-orders").json()
        assert len(after) == len(before) + 1
        assert after[0]["order_number"] == created["order_number"]

    def test_get_restock_orders_warehouse_filter(self, client):
        _post_order(client, warehouse="London")
        data = client.get("/api/restock-orders?warehouse=London").json()
        assert len(data) > 0
        for order in data:
            assert order["warehouse"] == "London"

    def test_restock_orders_do_not_affect_customer_orders(self, client):
        orders_before = len(client.get("/api/orders").json())
        summary_before = client.get("/api/dashboard/summary").json()
        assert _post_order(client).status_code == 201
        assert len(client.get("/api/orders").json()) == orders_before
        assert client.get("/api/dashboard/summary").json() == summary_before
