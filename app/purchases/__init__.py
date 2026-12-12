"""Purchase and behavioural data layer (Milestone 3).

Public API:
- app.purchases.service          purchase lifecycle, items, funding, reconciliation
- app.purchases.classification   three-dimension labels + provenance
- app.purchases.behaviour        optional behavioural observations
- app.purchases.cash             cash purchase integration (reuses M2 manual service)
"""

from app.purchases.behaviour import (
    get_observation,
    observations_for,
    record_observation,
)
from app.purchases.cash import record_cash_purchase
from app.purchases.classification import (
    assign_item_labels,
    classifications_for,
    confirm_item_label,
    create_label,
    find_label,
    get_label,
    labels_for,
    seed_default_labels,
)
from app.purchases.service import (
    add_item,
    allocate_funding,
    allocations_for,
    cancel_purchase,
    complete_purchase,
    create_purchase,
    expenditure_reconciliation,
    funding_summary,
    get_item,
    get_purchase,
    get_transaction_amount,
    items_for,
    list_purchases,
    release_funding,
    update_item,
    update_purchase,
)

__all__ = [
    # lifecycle
    "create_purchase",
    "get_purchase",
    "list_purchases",
    "update_purchase",
    "complete_purchase",
    "cancel_purchase",
    # items
    "add_item",
    "get_item",
    "items_for",
    "update_item",
    # funding
    "allocate_funding",
    "release_funding",
    "allocations_for",
    "funding_summary",
    # reconciliation
    "expenditure_reconciliation",
    "get_transaction_amount",
    # classification
    "seed_default_labels",
    "create_label",
    "get_label",
    "find_label",
    "labels_for",
    "assign_item_labels",
    "confirm_item_label",
    "classifications_for",
    # behaviour
    "record_observation",
    "get_observation",
    "observations_for",
    # cash integration
    "record_cash_purchase",
]
