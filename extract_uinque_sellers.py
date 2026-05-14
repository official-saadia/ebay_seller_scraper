import re
import os
import glob

import pandas as pd


def parse_items_sold(value):
    """
    Convert a human-readable sales number like '2K', '1.5M' into a plain integer.

    Returns 0 if the value is missing or cannot be parsed.

    Examples:
        '2K'  → 2000
        '1.5M' → 1500000
        '3B'  → 3000000000
    """
    if pd.isna(value):
        return 0
    val = str(value).strip().upper()
    match = re.match(r"^(\d+(\.\d+)?)([KMB]?)$", val)
    if not match:
        return 0
    num    = float(match.group(1))
    suffix = match.group(3)
    if suffix == "K":
        num *= 1_000
    elif suffix == "M":
        num *= 1_000_000
    elif suffix == "B":
        num *= 1_000_000_000
    return int(num)


def load_filtered_sellers(path, ITEMS_SOLD_THRESHOLD):
    """
    Load sellers from a single CSV file and return them as a dictionary
    keyed by seller_id.

    Filtering rules:
      - Must have a valid seller_id and seller_username
      - items_sold_num must be greater than 0
      - If items_sold_num >= threshold, location must be present
      - Keeps the record with the highest items_sold_num per seller

    Args:
        path:                Path to the seller CSV file.
        ITEMS_SOLD_THRESHOLD: Minimum items sold to require a location field.

    Returns:
        A dict of {seller_id: {column: value, ...}}, or empty dict if file missing.
    """
    if not os.path.exists(path):
        return {}

    df = pd.read_csv(path)
    df["items_sold_num"] = pd.to_numeric(df["items_sold_num"], errors="coerce")

    df = df[
        df["seller_id"].notna()
        & (df["seller_id"].astype(str).str.strip() != "")
        & df["seller_username"].notna()
        & (df["seller_username"].astype(str).str.strip() != "")
        & (df["items_sold_num"] > 0)
    ]

    # Drop sellers with high sales but no location
    df = df[
        ~(
            (df["items_sold_num"] >= ITEMS_SOLD_THRESHOLD)
            & (df["location"].isna() | (df["location"].astype(str).str.strip() == ""))
        )
    ]

    df = df.sort_values(by="items_sold_num", ascending=False)
    df = df.drop_duplicates(subset="seller_id", keep="first")

    sellers = df.set_index("seller_id").to_dict(orient="index")
    print(len(sellers))
    return sellers


def merge_seller_dicts(df1, df2):
    """
    Merge two seller DataFrames into a single dictionary, preferring df1
    when the same seller_id exists in both.

    Useful for combining scraped data from two separate runs or directories.

    Args:
        df1: Primary seller DataFrame (its records take priority).
        df2: Secondary seller DataFrame (used for sellers not in df1).

    Returns:
        A dict of {seller_id: {column: value, ...}}.
    """
    if df1.empty and df2.empty:
        return {}
    if df1.empty:
        return df2.set_index("seller_id").to_dict(orient="index")
    if df2.empty:
        return df1.set_index("seller_id").to_dict(orient="index")

    # Add rows from df2 only if the seller_id is not already in df1
    merged_df = pd.concat(
        [df1, df2[~df2["seller_id"].isin(df1["seller_id"])]],
        ignore_index=True,
    )
    merged_df = merged_df.sort_values(by="seller_id")
    return merged_df.set_index("seller_id").to_dict(orient="index")
