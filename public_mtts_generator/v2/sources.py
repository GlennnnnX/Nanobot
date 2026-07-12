from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from public_mtts_generator.v2.models import (
    FAVORITA_CASCADE_FAMILY,
    GENERATOR_SEED,
    M5_CASCADE_FAMILY,
    OLIST_CASCADE_FAMILY,
    OLIST_DELAY_CASCADE_FAMILY,
)


def _rank_key(family: str, context_key: str, *, seed: int) -> str:
    return hashlib.sha256(f"{seed}|{family}|{context_key}".encode("utf-8")).hexdigest()


def rank_contexts(
    family: str,
    contexts: Iterable[dict[str, Any]],
    *,
    key_fields: tuple[str, ...],
    seed: int = GENERATOR_SEED,
) -> list[dict[str, Any]]:
    return sorted(
        contexts,
        key=lambda row: _rank_key(
            family,
            "|".join(str(row[field]) for field in key_fields),
            seed=seed,
        ),
    )


def _write_frame(
    frame: pd.DataFrame,
    path: Path,
    *,
    sort_columns: list[str],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if sort_columns:
        frame = frame.sort_values(sort_columns, kind="mergesort")
    for column in frame.columns:
        if pd.api.types.is_datetime64_any_dtype(frame[column]):
            frame[column] = frame[column].dt.strftime("%Y-%m-%d")
    frame.to_csv(path, index=False, lineterminator="\n", float_format="%.10g")


@dataclass
class M5Source:
    root: Path
    sales_path: Path
    sales: pd.DataFrame
    calendar: pd.DataFrame

    @classmethod
    def load(cls, root: Path) -> "M5Source":
        root = root.resolve()
        sales_path = root / "sales_train_validation.csv"
        if not sales_path.is_file():
            sales_path = root / "sales_train_evaluation.csv"
        required = [sales_path, root / "calendar.csv", root / "sell_prices.csv"]
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            raise FileNotFoundError("missing M5 source files: " + ", ".join(missing))
        id_columns = ["item_id", "dept_id", "cat_id", "store_id", "state_id"]
        day_columns = [f"d_{day}" for day in range(1800, 1912)]
        sales = pd.read_csv(sales_path, usecols=[*id_columns, *day_columns])
        calendar = pd.read_csv(
            root / "calendar.csv",
            usecols=["d", "date", "wm_yr_wk"],
        )
        return cls(root=root, sales_path=sales_path, sales=sales, calendar=calendar)

    def revenue_contexts(self) -> list[dict[str, Any]]:
        contexts = [
            {"store_id": str(value)}
            for value in sorted(self.sales["store_id"].astype(str).unique())
        ]
        return rank_contexts(
            "m5_revenue_window_extrema",
            contexts,
            key_fields=("store_id",),
        )

    def price_contexts(self) -> list[dict[str, Any]]:
        contexts = [
            {"store_id": str(store), "dept_id": str(dept)}
            for store, dept in self.sales[["store_id", "dept_id"]]
            .drop_duplicates()
            .itertuples(index=False, name=None)
        ]
        return rank_contexts(
            "m5_same_store_price_adjusted",
            contexts,
            key_fields=("store_id", "dept_id"),
        )

    def cascade_contexts(self) -> list[dict[str, Any]]:
        contexts = []
        for state_id, group in self.sales.groupby("state_id", sort=True):
            contexts.append(
                {
                    "state_id": str(state_id),
                    "store_ids": sorted(group["store_id"].astype(str).unique()),
                }
            )
        if len(contexts) > 1:
            contexts.append(
                {
                    "state_id": "ALL",
                    "store_ids": sorted(self.sales["store_id"].astype(str).unique()),
                }
            )
        return rank_contexts(
            M5_CASCADE_FAMILY,
            contexts,
            key_fields=("state_id",),
        )

    def materialize(
        self,
        *,
        context: dict[str, Any],
        day_start: int,
        day_end: int,
        output_dir: Path,
    ) -> dict[str, str]:
        days = [f"d_{day}" for day in range(day_start, day_end + 1)]
        store_ids = {
            str(value)
            for value in context.get("store_ids", [context.get("store_id")])
        }
        rows = self.sales[self.sales["store_id"].astype(str).isin(store_ids)].copy()
        if context.get("dept_id") is not None:
            rows = rows[rows["dept_id"].astype(str) == str(context["dept_id"])].copy()
        if rows.empty:
            raise ValueError(f"M5 context has no sales rows: {context}")
        sales_name = self.sales_path.name
        _write_frame(
            rows[["item_id", "dept_id", "cat_id", "store_id", "state_id", *days]],
            output_dir / sales_name,
            sort_columns=["store_id", "dept_id", "item_id"],
        )

        calendar = self.calendar[self.calendar["d"].isin(days)].copy()
        calendar["_day"] = calendar["d"].str.removeprefix("d_").astype(int)
        _write_frame(
            calendar[["d", "date", "wm_yr_wk", "_day"]].rename(
                columns={"_day": "day_number"}
            ),
            output_dir / "calendar.csv",
            sort_columns=["day_number"],
        )

        item_ids = set(rows["item_id"].astype(str))
        week_ids = set(calendar["wm_yr_wk"])
        price_chunks: list[pd.DataFrame] = []
        for chunk in pd.read_csv(
            self.root / "sell_prices.csv",
            usecols=["store_id", "item_id", "wm_yr_wk", "sell_price"],
            chunksize=500_000,
        ):
            selected = chunk[
                chunk["store_id"].astype(str).isin(store_ids)
                & chunk["item_id"].astype(str).isin(item_ids)
                & chunk["wm_yr_wk"].isin(week_ids)
            ]
            if not selected.empty:
                price_chunks.append(selected)
        prices = (
            pd.concat(price_chunks, ignore_index=True)
            if price_chunks
            else pd.DataFrame(columns=["store_id", "item_id", "wm_yr_wk", "sell_price"])
        )
        _write_frame(
            prices,
            output_dir / "sell_prices.csv",
            sort_columns=["store_id", "item_id", "wm_yr_wk"],
        )
        return {
            "sales": sales_name,
            "calendar": "calendar.csv",
            "prices": "sell_prices.csv",
        }


@dataclass
class OlistSource:
    root: Path
    customers: pd.DataFrame
    orders: pd.DataFrame

    FILES = {
        "customers": "olist_customers_dataset.csv",
        "orders": "olist_orders_dataset.csv",
        "items": "olist_order_items_dataset.csv",
        "payments": "olist_order_payments_dataset.csv",
        "reviews": "olist_order_reviews_dataset.csv",
        "products": "olist_products_dataset.csv",
        "sellers": "olist_sellers_dataset.csv",
        "translation": "product_category_name_translation.csv",
    }

    @classmethod
    def load(cls, root: Path) -> "OlistSource":
        root = root.resolve()
        missing = [name for name in cls.FILES.values() if not (root / name).is_file()]
        if missing:
            raise FileNotFoundError("missing Olist source files: " + ", ".join(missing))
        customers = pd.read_csv(root / cls.FILES["customers"], dtype=str)
        orders = pd.read_csv(
            root / cls.FILES["orders"],
            parse_dates=["order_purchase_timestamp"],
        )
        return cls(root=root, customers=customers, orders=orders)

    def cascade_contexts(
        self,
        *,
        family: str = OLIST_CASCADE_FAMILY,
    ) -> list[dict[str, Any]]:
        if family not in {OLIST_CASCADE_FAMILY, OLIST_DELAY_CASCADE_FAMILY}:
            raise ValueError(f"unsupported Olist family: {family}")
        counts = (
            self.customers.groupby("customer_state", as_index=False)
            .agg(candidate_customers=("customer_id", "size"))
            .sort_values(
                ["candidate_customers", "customer_state"],
                ascending=[False, True],
                kind="mergesort",
            )
            .head(4)
        )
        contexts = [
            {
                "customer_state": str(row.customer_state),
                "candidate_customers": int(row.candidate_customers),
            }
            for row in counts.itertuples(index=False)
            if int(row.candidate_customers) >= 5_000
        ]
        return rank_contexts(
            family,
            contexts,
            key_fields=("customer_state",),
        )

    def materialize(
        self,
        *,
        context: dict[str, Any],
        output_dir: Path,
    ) -> dict[str, str]:
        customers = self.customers[
            self.customers["customer_state"].astype(str).eq(
                str(context["customer_state"])
            )
        ].copy()
        customer_ids = set(customers["customer_id"].astype(str))
        start = pd.Timestamp(context.get("start_date", "2017-01-01"))
        end = pd.Timestamp(context.get("end_date", "2018-08-31"))
        orders = self.orders[
            self.orders["customer_id"].astype(str).isin(customer_ids)
            & self.orders["order_purchase_timestamp"].between(
                start, end + pd.Timedelta(days=1), inclusive="left"
            )
        ].copy()
        if orders.empty:
            raise ValueError(f"Olist context has no orders: {context}")
        order_ids = set(orders["order_id"].astype(str))
        items = pd.read_csv(self.root / self.FILES["items"])
        items = items[items["order_id"].astype(str).isin(order_ids)].copy()
        product_ids = set(items["product_id"].astype(str))
        seller_ids = set(items["seller_id"].astype(str))
        products = pd.read_csv(self.root / self.FILES["products"])
        products = products[
            products["product_id"].astype(str).isin(product_ids)
        ].copy()
        sellers = pd.read_csv(self.root / self.FILES["sellers"])
        sellers = sellers[sellers["seller_id"].astype(str).isin(seller_ids)].copy()
        categories = set(products["product_category_name"].dropna().astype(str))
        translation = pd.read_csv(self.root / self.FILES["translation"])
        translation = translation[
            translation["product_category_name"].astype(str).isin(categories)
        ].copy()
        payments = pd.read_csv(self.root / self.FILES["payments"])
        payments = payments[payments["order_id"].astype(str).isin(order_ids)].copy()
        reviews = pd.read_csv(self.root / self.FILES["reviews"])
        reviews = reviews[reviews["order_id"].astype(str).isin(order_ids)].copy()

        frames = {
            "customers": (customers, ["customer_id"]),
            "orders": (orders, ["order_purchase_timestamp", "order_id"]),
            "items": (items, ["order_id", "order_item_id"]),
            "payments": (payments, ["order_id", "payment_sequential"]),
            "reviews": (reviews, ["order_id", "review_id"]),
            "products": (products, ["product_id"]),
            "sellers": (sellers, ["seller_id"]),
            "translation": (translation, ["product_category_name"]),
        }
        for role, (frame, sort_columns) in frames.items():
            _write_frame(
                frame,
                output_dir / self.FILES[role],
                sort_columns=sort_columns,
            )
        return dict(self.FILES)


def _duckdb():
    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("duckdb==1.5.4 is required for Generator v2") from exc
    return duckdb


@dataclass
class FavoritaSource:
    root: Path
    train_source: Path
    stores: pd.DataFrame
    items: pd.DataFrame
    transactions: pd.DataFrame

    @classmethod
    def load(
        cls,
        root: Path,
        *,
        train_cache: Path | None = None,
    ) -> "FavoritaSource":
        root = root.resolve()
        train_source = (train_cache or root / "train.csv").resolve()
        required = [
            train_source,
            root / "stores.csv",
            root / "items.csv",
            root / "transactions.csv",
        ]
        missing = [str(path) for path in required if not path.is_file()]
        if missing:
            raise FileNotFoundError(
                "missing Favorita source files: " + ", ".join(missing)
            )
        stores = pd.read_csv(root / "stores.csv")
        items = pd.read_csv(root / "items.csv")
        transactions = pd.read_csv(root / "transactions.csv")
        transactions["date"] = pd.to_datetime(transactions["date"])
        return cls(
            root=root,
            train_source=train_source,
            stores=stores,
            items=items,
            transactions=transactions,
        )

    def _connect(self):
        connection = _duckdb().connect(":memory:")
        source_literal = str(self.train_source).replace("'", "''")
        if self.train_source.suffix.lower() == ".parquet":
            connection.execute(
                f"CREATE VIEW train_all AS SELECT * FROM read_parquet('{source_literal}')"
            )
        else:
            connection.execute(
                "CREATE VIEW train_all AS SELECT * FROM "
                f"read_csv_auto('{source_literal}', header=true)"
            )
        connection.execute(
            "CREATE TABLE items_dim AS SELECT * FROM read_csv_auto(?, header=true)",
            [str(self.root / "items.csv")],
        )
        connection.execute(
            "CREATE TABLE stores_dim AS SELECT * FROM read_csv_auto(?, header=true)",
            [str(self.root / "stores.csv")],
        )
        return connection

    def promotion_contexts(self) -> list[dict[str, Any]]:
        connection = self._connect()
        try:
            rows = connection.execute(
                """
                WITH raw AS (
                  SELECT
                    CAST(t.date AS DATE) AS date,
                    CAST(t.store_nbr AS INTEGER) AS store_nbr,
                    CAST(t.item_nbr AS INTEGER) AS item_nbr,
                    CAST(t.unit_sales AS DOUBLE) AS unit_sales,
                    lower(trim(CAST(t.onpromotion AS VARCHAR))) IN ('true','1')
                      AS is_true,
                    lower(trim(CAST(t.onpromotion AS VARCHAR))) IN ('false','0')
                      AS is_false
                  FROM train_all t
                  WHERE CAST(t.date AS DATE)
                    BETWEEN DATE '2017-04-24' AND DATE '2017-08-13'
                ), true_rows AS (
                  SELECT *,
                    date - CAST(row_number() OVER (
                      PARTITION BY store_nbr,item_nbr ORDER BY date
                    ) AS INTEGER) * INTERVAL 1 DAY AS run_group
                  FROM raw
                  WHERE is_true AND unit_sales >= 0
                ), runs AS (
                  SELECT store_nbr,item_nbr,run_group,
                    min(date) AS promo_start,max(date) AS promo_end,count(*) AS run_days
                  FROM true_rows
                  GROUP BY store_nbr,item_nbr,run_group
                  HAVING count(*) BETWEEN 3 AND 7
                ), bounded AS (
                  SELECT r.*
                  FROM runs r
                  INNER JOIN raw before_row
                    ON before_row.store_nbr=r.store_nbr
                   AND before_row.item_nbr=r.item_nbr
                   AND before_row.date=r.promo_start-INTERVAL 1 DAY
                   AND before_row.is_false AND before_row.unit_sales >= 0
                  INNER JOIN raw after_row
                    ON after_row.store_nbr=r.store_nbr
                   AND after_row.item_nbr=r.item_nbr
                   AND after_row.date=r.promo_end+INTERVAL 1 DAY
                   AND after_row.is_false AND after_row.unit_sales >= 0
                ), matched_refs AS (
                  SELECT r.store_nbr,r.item_nbr,r.promo_start,r.promo_end,r.run_days,
                    active.date AS active_date,active.unit_sales AS promo_sales,
                    l.lag_days,baseline.unit_sales AS baseline_sales,
                    baseline.is_false AS baseline_false
                  FROM bounded r
                  INNER JOIN raw active
                    ON active.store_nbr=r.store_nbr AND active.item_nbr=r.item_nbr
                   AND active.date BETWEEN r.promo_start AND r.promo_end
                   AND active.is_true AND active.unit_sales >= 0
                  CROSS JOIN (VALUES (7),(14),(21),(28)) l(lag_days)
                  LEFT JOIN raw baseline
                    ON baseline.store_nbr=r.store_nbr
                   AND baseline.item_nbr=r.item_nbr
                   AND baseline.date=active.date-l.lag_days*INTERVAL 1 DAY
                ), eligible_runs AS (
                  SELECT store_nbr,item_nbr,promo_start,promo_end,run_days
                  FROM matched_refs
                  GROUP BY store_nbr,item_nbr,promo_start,promo_end,run_days
                  HAVING count(baseline_sales)=4*run_days
                     AND bool_and(
                       coalesce(baseline_false AND baseline_sales >= 0, false)
                     )
                     AND avg(baseline_sales) >= 10
                ), labeled AS (
                  SELECT e.*,CAST(i.family AS VARCHAR) AS family,
                    CAST(s.state AS VARCHAR) AS state,CAST(s.type AS VARCHAR) AS type
                  FROM eligible_runs e
                  INNER JOIN items_dim i USING(item_nbr)
                  INNER JOIN stores_dim s USING(store_nbr)
                )
                SELECT state,type,family,
                  count(DISTINCT CAST(store_nbr AS VARCHAR)||':'||CAST(item_nbr AS VARCHAR))
                    AS candidate_entities,
                  count(DISTINCT promo_start) AS candidate_windows
                FROM labeled
                GROUP BY state,type,family
                HAVING candidate_entities >= 5
                   AND count(DISTINCT promo_start) >= 3
                """
            ).fetchall()
        finally:
            connection.close()
        contexts = [
            {
                "state": row[0],
                "store_type": row[1],
                "target_family": row[2],
                "candidate_entities": int(row[3]),
                "candidate_windows": int(row[4]),
            }
            for row in rows
        ]
        return rank_contexts(
            "favorita_contiguous_promotion_lift",
            contexts,
            key_fields=("state", "store_type", "target_family"),
        )

    def transaction_contexts(self) -> list[dict[str, Any]]:
        contexts = [
            {"state": str(state), "store_type": str(store_type)}
            for state, store_type in self.stores[["state", "type"]]
            .drop_duplicates()
            .itertuples(index=False, name=None)
        ]
        return rank_contexts(
            "favorita_transaction_shapley_decomposition",
            contexts,
            key_fields=("state", "store_type"),
        )

    def cascade_contexts(self) -> list[dict[str, Any]]:
        contexts = {
            (str(state), str(store_type))
            for state, store_type in self.stores[["state", "type"]]
            .drop_duplicates()
            .itertuples(index=False, name=None)
        }
        return rank_contexts(
            FAVORITA_CASCADE_FAMILY,
            [
                {"state": state, "store_type": store_type}
                for state, store_type in contexts
            ],
            key_fields=("state", "store_type"),
        )

    def _store_pool(
        self,
        *,
        family: str,
        context: dict[str, Any],
    ) -> list[int]:
        target = (
            self.stores[
                (self.stores["state"].astype(str) == str(context["state"]))
                & (self.stores["type"].astype(str) == str(context["store_type"]))
            ]["store_nbr"]
            .astype(int)
            .tolist()
        )
        context_key = "|".join(
            str(context[key])
            for key in ("state", "store_type", "target_family")
            if key in context
        )
        target = sorted(
            target,
            key=lambda store: _rank_key(
                family,
                f"{context_key}|target_store|{store}",
                seed=GENERATOR_SEED,
            ),
        )[:4]
        distractors = [
            int(store)
            for store in self.stores["store_nbr"].astype(int)
            if int(store) not in target
        ]
        distractors = sorted(
            distractors,
            key=lambda store: _rank_key(
                family,
                f"{context_key}|distractor_store|{store}",
                seed=GENERATOR_SEED,
            ),
        )
        return [*target, *distractors[: 6 - len(target)]]

    def materialize(
        self,
        *,
        family: str,
        context: dict[str, Any],
        output_dir: Path,
    ) -> tuple[dict[str, str], list[int]]:
        stores = self._store_pool(family=family, context=context)
        if len(stores) != 6:
            raise ValueError("Favorita context requires exactly six stores")
        connection = self._connect()
        try:
            if family == "favorita_contiguous_promotion_lift":
                other_families = [
                    str(value)
                    for value in sorted(self.items["family"].astype(str).unique())
                    if str(value) != str(context["target_family"])
                ]
                other_families = sorted(
                    other_families,
                    key=lambda value: _rank_key(
                        family,
                        f"{context['state']}|{context['store_type']}|"
                        f"{context['target_family']}|distractor_family|{value}",
                        seed=GENERATOR_SEED,
                    ),
                )[:2]
                families = [str(context["target_family"]), *other_families]
                query = """
                    SELECT t.id,CAST(t.date AS DATE) AS date,
                      CAST(t.store_nbr AS INTEGER) AS store_nbr,
                      CAST(t.item_nbr AS INTEGER) AS item_nbr,
                      CAST(t.unit_sales AS DOUBLE) AS unit_sales,t.onpromotion
                    FROM train_all t INNER JOIN items_dim i USING(item_nbr)
                    WHERE CAST(t.date AS DATE) BETWEEN DATE '2017-04-24' AND DATE '2017-08-13'
                      AND CAST(t.store_nbr AS INTEGER) IN (SELECT * FROM unnest(?))
                      AND CAST(i.family AS VARCHAR) IN (SELECT * FROM unnest(?))
                    ORDER BY date,store_nbr,item_nbr
                """
                train = connection.execute(query, [stores, families]).fetch_df()
                table_roles = {
                    "train": "train.csv",
                    "items": "items.csv",
                    "stores": "stores.csv",
                }
            elif family == FAVORITA_CASCADE_FAMILY:
                query = """
                    SELECT t.id,CAST(t.date AS DATE) AS date,
                      CAST(t.store_nbr AS INTEGER) AS store_nbr,
                      CAST(t.item_nbr AS INTEGER) AS item_nbr,
                      CAST(t.unit_sales AS DOUBLE) AS unit_sales,t.onpromotion
                    FROM train_all t
                    WHERE CAST(t.date AS DATE) BETWEEN DATE '2017-04-24' AND DATE '2017-08-13'
                      AND CAST(t.store_nbr AS INTEGER) IN (SELECT * FROM unnest(?))
                    ORDER BY date,store_nbr,item_nbr
                """
                train = connection.execute(query, [stores]).fetch_df()
                table_roles = {
                    "train": "train.csv",
                    "items": "items.csv",
                    "stores": "stores.csv",
                    "transactions": "transactions.csv",
                }
            else:
                query = """
                    SELECT t.id,CAST(t.date AS DATE) AS date,
                      CAST(t.store_nbr AS INTEGER) AS store_nbr,
                      CAST(t.item_nbr AS INTEGER) AS item_nbr,
                      CAST(t.unit_sales AS DOUBLE) AS unit_sales,t.onpromotion
                    FROM train_all t
                    WHERE CAST(t.date AS DATE) BETWEEN DATE '2017-05-22' AND DATE '2017-08-13'
                      AND CAST(t.store_nbr AS INTEGER) IN (SELECT * FROM unnest(?))
                    ORDER BY date,store_nbr,item_nbr
                """
                train = connection.execute(query, [stores]).fetch_df()
                table_roles = {
                    "train": "train.csv",
                    "items": "items.csv",
                    "stores": "stores.csv",
                    "transactions": "transactions.csv",
                }
        finally:
            connection.close()
        if train.empty:
            raise ValueError(f"Favorita context has no train rows: {context}")

        item_ids = set(train["item_nbr"].astype(int))
        items = self.items[self.items["item_nbr"].astype(int).isin(item_ids)].copy()
        stores_frame = self.stores[
            self.stores["store_nbr"].astype(int).isin(stores)
        ].copy()
        _write_frame(
            train,
            output_dir / "train.csv",
            sort_columns=["date", "store_nbr", "item_nbr"],
        )
        _write_frame(
            items,
            output_dir / "items.csv",
            sort_columns=["item_nbr"],
        )
        _write_frame(
            stores_frame,
            output_dir / "stores.csv",
            sort_columns=["store_nbr"],
        )
        if "transactions" in table_roles:
            transaction_start = (
                "2017-04-24"
                if family == FAVORITA_CASCADE_FAMILY
                else "2017-05-22"
            )
            tx = self.transactions[
                self.transactions["store_nbr"].astype(int).isin(stores)
                & self.transactions["date"].between(
                    transaction_start, "2017-08-13"
                )
            ].copy()
            _write_frame(
                tx,
                output_dir / "transactions.csv",
                sort_columns=["date", "store_nbr"],
            )
        return table_roles, stores
