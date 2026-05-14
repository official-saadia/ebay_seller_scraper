import os
import pandas as pd


def process_folders(folder1, folder2, output_folder, drop_cols=None):
    """
    Merge two folders of seller CSV files, apply UK + 150K filter,
    and write the results to an output folder.

    folder1 is treated as the master — its records take priority.
    Records from folder2 are only included if the seller is not
    already present in folder1.

    Note: output writing is currently commented out in this version.
    Use process_foldersV2 for the active production version.

    Args:
        folder1:       Primary folder (master records).
        folder2:       Secondary folder (supplement records).
        output_folder: Destination folder for filtered CSVs.
        drop_cols:     Unused — columns are hardcoded inside the function.
    """
    os.makedirs(output_folder, exist_ok=True)
    files1 = [f for f in os.listdir(folder1) if f.endswith(".csv")]

    for fname in files1:
        file1       = os.path.join(folder1, fname)
        file2       = os.path.join(folder2, fname)
        output_file = os.path.join(output_folder, fname)

        if not os.path.exists(file2):
            print(f"Skipping {fname} — not found in {folder2}")
            continue

        print(f"Processing {fname}")

        df1 = pd.read_csv(file1)
        df2 = pd.read_csv(file2)

        # Deduplicate within each file using page+product_link as a composite key
        df1["__key"] = df1["page"].astype(str) + "|" + df1["product_link"].astype(str)
        df1 = df1.drop_duplicates(subset="__key", keep="last")

        df2["__key"] = df2["page"].astype(str) + "|" + df2["product_link"].astype(str)
        df2 = df2.drop_duplicates(subset="__key", keep="last")

        # Only add rows from df2 that don't already exist in df1
        df2 = df2[~df2["__key"].isin(set(df1["__key"]))]
        df  = pd.concat([df1, df2], ignore_index=True)

        df["items_sold_num"] = pd.to_numeric(df["items_sold_num"], errors="coerce")
        df["page"]           = pd.to_numeric(df["page"],           errors="coerce")
        df["location"]       = df["location"].astype(str)

        # Keep only UK sellers with 150K+ items sold
        df = df[
            (df["location"].str.strip().str.lower() == "united kingdom")
            & (df["items_sold_num"] >= 150_000)
        ]
        df = df.sort_values(by="page", ascending=True)

        # Remove internal/operational columns before delivery
        cols_to_drop = [
            "id", "seller_id", "source_row_id", "created_at",
            "remarks", "items_sold_num", "seller", "__key", "duplicate_of",
        ]
        df = df.drop(columns=[c for c in cols_to_drop if c in df.columns])

        # df.to_csv(output_file, index=False)  # uncomment to enable writing
        print(f"Filtered data written to {output_file}")


def process_foldersV2(input_dir, output_dir, drop_cols=None):
    """
    Recursively scan a folder of seller CSV files, apply UK + 150K filter,
    and write filtered results to a mirrored output folder structure.

    This is the active production version used to prepare data for the client.

    Filtering rules applied:
      - Location must be 'United Kingdom' (case-insensitive)
      - items_sold_num must be >= 150,000
      - Rows are sorted by page number ascending
      - Internal columns are removed from the output

    Args:
        input_dir:  Root folder containing seller CSV files (searched recursively).
        output_dir: Root folder where filtered CSVs will be written.
        drop_cols:  Unused — columns to drop are hardcoded inside the function.
    """
    os.makedirs(output_dir, exist_ok=True)
    count = 0

    for root, _, files in os.walk(input_dir):
        for file in files:
            if not file.endswith(".csv"):
                continue

            count      += 1
            input_path  = os.path.join(root, file)
            rel_path    = os.path.relpath(input_path, input_dir)
            output_path = os.path.join(output_dir, rel_path)

            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            print(f"Processing {file}")

            df = pd.read_csv(input_path)

            # Deduplicate using page + product_link composite key
            df["__key"] = df["page"].astype(str) + "|" + df["product_link"].astype(str)
            df = df.drop_duplicates(subset="__key", keep="last")

            df["items_sold_num"] = pd.to_numeric(df["items_sold_num"], errors="coerce")
            df["page"]           = pd.to_numeric(df["page"],           errors="coerce")
            df["location"]       = df["location"].astype(str)

            # Keep only UK sellers with 150K+ items sold
            df = df[
                (df["location"].str.strip().str.lower() == "united kingdom")
                & (df["items_sold_num"] >= 150_000)
            ]
            df = df.sort_values(by="page", ascending=True)

            # Remove internal/operational columns before delivery
            cols_to_drop = [
                "id", "seller_id", "source_row_id", "created_at",
                "remarks", "items_sold_num", "seller", "__key", "duplicate_of",
            ]
            df = df.drop(columns=[c for c in cols_to_drop if c in df.columns])

            df.to_csv(output_path, index=False)
            print(f"Filtered data written to {output_path}")

    print(f"Total files processed: {count}")


if __name__ == "__main__":
    process_foldersV2(
        "ebay_scraper/categories/scraped_data/motors/sellers",
        "ebay_scraper/categories/scraped_data/motors/for_client",
    )
