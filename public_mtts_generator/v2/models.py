from __future__ import annotations

from dataclasses import dataclass


GENERATOR_VERSION = "public_mtts_generator_v2.1"
GENERATOR_SEED = 20260710
DATE_SHIFT_DAYS = 364
OLIST_DATE_SHIFT_DAYS = 365

M5_CASCADE_FAMILY = "m5_dept_price_cascade"
FAVORITA_CASCADE_FAMILY = "favorita_promotion_transaction_cascade"
OLIST_CASCADE_FAMILY = "olist_delivery_payment_review_cascade"
OLIST_DELAY_CASCADE_FAMILY = "olist_delivery_delay_review_cascade"


@dataclass(frozen=True)
class FamilySpec:
    family: str
    dataset: str
    horizon_start: str
    horizon_end: str
    required_table_roles: tuple[str, ...]
    required_join_count: int
    label_join_count: int = 0
    minimum_entities: int = 5
    minimum_windows: int = 3

    @property
    def substantive_join_count(self) -> int:
        return self.required_join_count - self.label_join_count


FAMILY_SPECS = {
    "m5_revenue_window_extrema": FamilySpec(
        family="m5_revenue_window_extrema",
        dataset="m5",
        horizon_start="d_1800",
        horizon_end="d_1883",
        required_table_roles=("sales", "calendar", "prices"),
        required_join_count=2,
    ),
    "m5_same_store_price_adjusted": FamilySpec(
        family="m5_same_store_price_adjusted",
        dataset="m5",
        horizon_start="d_1800",
        horizon_end="d_1911",
        required_table_roles=("sales", "calendar", "prices"),
        required_join_count=2,
    ),
    "favorita_contiguous_promotion_lift": FamilySpec(
        family="favorita_contiguous_promotion_lift",
        dataset="favorita",
        horizon_start="2017-04-24",
        horizon_end="2017-08-13",
        required_table_roles=("train", "items", "stores"),
        required_join_count=2,
    ),
    "favorita_transaction_shapley_decomposition": FamilySpec(
        family="favorita_transaction_shapley_decomposition",
        dataset="favorita",
        horizon_start="2017-05-22",
        horizon_end="2017-08-13",
        required_table_roles=("train", "items", "stores", "transactions"),
        required_join_count=3,
    ),
    M5_CASCADE_FAMILY: FamilySpec(
        family=M5_CASCADE_FAMILY,
        dataset="m5",
        horizon_start="d_1800",
        horizon_end="d_1911",
        required_table_roles=("sales", "calendar", "prices"),
        required_join_count=2,
    ),
    FAVORITA_CASCADE_FAMILY: FamilySpec(
        family=FAVORITA_CASCADE_FAMILY,
        dataset="favorita",
        horizon_start="2017-04-24",
        horizon_end="2017-08-13",
        required_table_roles=("train", "items", "stores", "transactions"),
        required_join_count=3,
    ),
    OLIST_CASCADE_FAMILY: FamilySpec(
        family=OLIST_CASCADE_FAMILY,
        dataset="olist",
        horizon_start="2017-01-01",
        horizon_end="2018-08-31",
        required_table_roles=(
            "customers",
            "orders",
            "items",
            "payments",
            "reviews",
            "products",
            "sellers",
            "translation",
        ),
        required_join_count=7,
        label_join_count=1,
    ),
    OLIST_DELAY_CASCADE_FAMILY: FamilySpec(
        family=OLIST_DELAY_CASCADE_FAMILY,
        dataset="olist",
        horizon_start="2017-01-01",
        horizon_end="2018-08-31",
        required_table_roles=(
            "customers",
            "orders",
            "items",
            "payments",
            "reviews",
            "products",
            "sellers",
            "translation",
        ),
        required_join_count=7,
        label_join_count=1,
    ),
}

V2_PILOT_FAMILIES = (
    "m5_revenue_window_extrema",
    "m5_same_store_price_adjusted",
    "favorita_contiguous_promotion_lift",
    "favorita_transaction_shapley_decomposition",
)
V21_PILOT_FAMILIES = (OLIST_DELAY_CASCADE_FAMILY, FAVORITA_CASCADE_FAMILY)
