import os
import pandas as pd

BOLD  = "\033[1m"
RESET = "\033[0m"


def get_csv_files_from_directory(directory):
    """
    Recursively find all CSV files in a directory and its subdirectories.

    Returns a sorted list of full file paths for consistent pairing
    between input and output directories.

    Args:
        directory: Root folder to search.

    Returns:
        Sorted list of CSV file paths.
    """
    csv_files = []
    for root, _, files in os.walk(directory):
        for file in files:
            if file.endswith(".csv"):
                csv_files.append(os.path.join(root, file))
    return sorted(csv_files)


def analyze_files(input_file_path, output_file_path):
    """
    Run a quality check between an input product CSV and its corresponding
    output seller CSV, printing any data issues found.

    Checks performed:
      1. IDs present in input (is_active=1) but missing from output
      2. Mismatch in duplicate_of == 0 count between input and output
      3. Rows with items_sold_num >= 150K but empty location in output
      4. Rows with items_sold_num == 0 and empty remarks in output
      5. Rows with is_active=1 and is_detail_extracted=0 in input
      6. Remarks containing seller ID mismatch or profile mismatch
      7. Remarks about 'Items sold not found' with empty seller_username
      8. UK sellers with 150K+ sales but missing business_address

    Args:
        input_file_path:  Path to the input product CSV (from Stage 1).
        output_file_path: Path to the output seller CSV (from Stage 2/3).

    Returns:
        Tuple of counts:
        (filtered_150k_empty_location, zero_sales_empty_remarks,
         not_extracted, seller_mismatches, items_sold_not_found, missing_ids)
    """
    print(f"{BOLD}\nAnalyzing {os.path.basename(input_file_path)}{RESET}")

    input_df  = pd.read_csv(input_file_path)
    output_df = pd.read_csv(output_file_path)
    print(f" input:  {input_file_path}\n output: {output_file_path}")

    # ── Check 1: IDs in input not present in output ──────────────────── #
    missing_ids = (
        set(input_df.loc[input_df["is_active"] == 1, "id"])
        - set(output_df["id"].unique())
    )
    if missing_ids:
        print(f"[Mismatch - IDs missing in output]")
        print(f"  Found {len(missing_ids)} IDs in input not in output")
        print(f"  Missing IDs: {list(missing_ids)[:20]}{'...' if len(missing_ids) > 20 else ''}")

    # ── Check 2: duplicate_of == 0 count mismatch ────────────────────── #
    matching_input_df  = input_df[input_df["is_active"] == 1].drop_duplicates(subset=["id"])
    matching_output_df = output_df[output_df["duplicate_of"] == 0].drop_duplicates(subset=["id"])

    # ── Check 3: 150K+ sales but empty location ───────────────────────── #
    filtered_output_df        = output_df[(output_df["items_sold_num"] >= 150000) & (output_df["location"].isna())]
    unique_filtered_output_df = filtered_output_df.drop_duplicates(subset=["id"], keep="last")

    # ── Check 4: Zero sales with empty remarks ────────────────────────── #
    zero_sales_df        = output_df[(output_df["items_sold_num"] == 0) & (output_df["remarks"].isna() | (output_df["remarks"] == ""))]
    unique_zero_sales_df = zero_sales_df.drop_duplicates(subset=["id"], keep="last")

    # ── Check 5: Active but not extracted ─────────────────────────────── #
    not_extracted_df        = input_df[(input_df["is_active"] == 1) & (input_df["is_detail_extracted"] == 0)]
    unique_not_extracted_df = not_extracted_df.drop_duplicates(subset=["id"], keep="last")

    output_df["remarks"]  = output_df["remarks"].astype(str)
    output_df["location"] = output_df["location"].astype(str)
    output_df_last = output_df.drop_duplicates(subset="id", keep="last")

    # ── Check 6: Seller ID or profile mismatch in remarks ─────────────── #
    seller_mismatch_df = output_df_last[
        output_df_last["remarks"].str.contains(
            "Seller's ID mismatch|seller's profile mismatched", case=False, na=False
        )
    ]

    # ── Check 7: Items sold not found with empty seller_username ──────── #
    items_not_found_df = output_df_last[
        output_df_last["remarks"].str.contains("Items sold not", case=False, na=False)
        & (output_df_last["seller_username"].isna() | (output_df_last["seller_username"] == ""))
    ]

    # ── Check 8: UK + 150K+ but missing business_address ─────────────── #
    business_address_missing_df = output_df_last[
        output_df_last["location"].str.contains("United Kingdom", case=False, na=False)
        & (output_df_last["items_sold_num"] >= 150000)
        & (output_df_last["business_address"].isna() | (output_df_last["business_address"] == ""))
    ]

    # ── Print results ─────────────────────────────────────────────────── #
    mismatch_found = False

    if len(matching_input_df) != len(matching_output_df):
        mismatch_found = True
        print(f"[Mismatch - duplicate_of == 0 count]")
        print(f"  Input:  {len(matching_input_df)} | Output: {len(matching_output_df)}")

    if len(filtered_output_df) != len(unique_filtered_output_df):
        mismatch_found = True
        print(f"[Mismatch - 150K+ sales with empty location]")
        print(f"  Total: {len(filtered_output_df)} | Unique: {len(unique_filtered_output_df)}")

    if len(zero_sales_df) != len(unique_zero_sales_df):
        mismatch_found = True
        print(f"[Mismatch - Zero sales with empty remarks]")
        print(f"  Affected IDs: {unique_zero_sales_df['id'].tolist()}")

    if len(not_extracted_df) != len(unique_not_extracted_df):
        mismatch_found = True
        print(f"[Mismatch - Active but not extracted]")
        print(f"  Total: {len(not_extracted_df)} | Unique: {len(unique_not_extracted_df)}")

    if not seller_mismatch_df.empty:
        mismatch_found = True
        print(f"[Remark - Seller ID mismatch or profile mismatch]")
        print(f"  Found {len(seller_mismatch_df)} issues")
        print(f"  Affected IDs: {seller_mismatch_df['id'].unique().tolist()}")

    if not items_not_found_df.empty:
        mismatch_found = True
        print(f"[Remark - Items sold not found with empty seller_username]")
        print(f"  Found {len(items_not_found_df)} issues")
        print(f"  Affected IDs: {items_not_found_df['id'].unique().tolist()}")

    if not business_address_missing_df.empty:
        mismatch_found = True
        print(f"[Mismatch - Business address missing for UK 150K+ sellers]")
        print(f"  Found {len(business_address_missing_df)} rows")
        print(f"  Affected IDs: {business_address_missing_df['id'].unique().tolist()}")

    if not mismatch_found:
        print("No mismatches found.")

    return (
        len(filtered_output_df),
        len(zero_sales_df),
        len(not_extracted_df),
        len(seller_mismatch_df),
        len(items_not_found_df),
        len(missing_ids),
    )


def main(input_dir, output_dir):
    """
    Run quality checks across all matching CSV file pairs in two directories.

    Matches files by their relative path from the root folder.
    Logs a warning if an input file has no corresponding output file.

    Args:
        input_dir:  Root folder containing input product CSVs.
        output_dir: Root folder containing output seller CSVs.
    """
    input_files  = get_csv_files_from_directory(input_dir)
    output_files = get_csv_files_from_directory(output_dir)

    if len(input_files) != len(output_files):
        print(f"{BOLD}Warning:{RESET} Input and output file counts differ.")

    for input_file_path in input_files:
        rel_path         = os.path.relpath(input_file_path, input_dir)
        output_file_path = os.path.join(output_dir, rel_path)

        if not os.path.exists(output_file_path):
            print(f"{BOLD}Warning:{RESET} Output missing for {rel_path}")
            continue

        analyze_files(input_file_path, output_file_path)


def search_product_link(input_dir, product_link):
    """
    Search all input CSV files for a specific product URL.

    Useful for debugging — lets you quickly find which file and row
    contains a given product_link.

    Args:
        input_dir:    Root folder to search for CSV files.
        product_link: The exact product URL to look for.
    """
    input_files = get_csv_files_from_directory(input_dir)
    found_any   = False

    print(f"\n{BOLD}Searching for:{RESET} {product_link}\n")

    for input_file_path in input_files:
        df      = pd.read_csv(input_file_path)
        matches = df[df["product_link"] == product_link]

        if not matches.empty:
            found_any = True
            print(f"Found in {os.path.basename(input_file_path)} ({len(matches)} rows)")
            print(matches[["id", "product_link", "is_active", "is_detail_extracted"]].to_string(index=False))
        else:
            print(f"Not found in {os.path.basename(input_file_path)}")

    if not found_any:
        print(f"\n{BOLD}Result:{RESET} Not found in any file.")
    else:
        print(f"\n{BOLD}Result:{RESET} Found in one or more files.")


if __name__ == "__main__":
    input_directory  = ""   # set before running
    output_directory = ""   # set before running
    main(input_directory, output_directory)
