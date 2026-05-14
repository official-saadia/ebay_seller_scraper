import os
import sys
import shutil

import pandas as pd

import configuration
import custom_logger
import date_util
from chrome_driver_manager import ChromeDriverManager
from seller_detail_extractor import SellerDetailExtractor
from db.mysql import MySQL
from db.categories import CategoryRepository

BOLD  = "\033[1m"
RESET = "\033[0m"

DUPLICATE_COLS = [
    "seller_id",
    "seller_link",
    "seller_link_complete",
    "partial_detail_extraction_status",
    "partial_detail_extraction_url",
]


# ──────────────────────────────────────────────────────────────────────────── #
#  Utility helpers                                                              #
# ──────────────────────────────────────────────────────────────────────────── #

def clear_folder_contents_recreate(folder_path):
    """
    Delete a folder and all its contents, then recreate it as an empty folder.

    Args:
        folder_path: Path to the folder to clear and recreate.
    """
    if os.path.exists(folder_path):
        shutil.rmtree(folder_path)
    os.makedirs(folder_path)


def update_duplicates(
    logger,
    df,
    output_path,
    cols_to_update=None,
    id_col="id",
    dup_col="duplicate_of",
    seller_col="seller_id",
):
    """
    Copy seller details from parent rows to their duplicate rows in the dataframe,
    then save the updated dataframe to CSV.

    A 'duplicate' row is one where the duplicate_of column points to another row's id.
    This avoids re-opening the seller detail page for products we've already processed.

    Args:
        logger:         Logger for progress messages.
        df:             The full product dataframe.
        output_path:    CSV file path to save the updated dataframe.
        cols_to_update: Columns to copy from parent to duplicate rows.
        id_col:         Column name for the unique row ID (default 'id').
        dup_col:        Column name indicating which row this is a duplicate of.
        seller_col:     Column name for seller ID, used to skip rows with no seller.
    """
    if cols_to_update is None:
        cols_to_update = DUPLICATE_COLS

    logger.info(f"Updating duplicates in {output_path}")
    total_updated = 0

    parent_ids    = df.loc[df[dup_col] > 0, dup_col].unique()
    df["remarks"] = df["remarks"].astype(str)

    for parent_id in parent_ids:
        parent_rows = df[df[id_col] == parent_id]
        if parent_rows.empty:
            continue

        parent_row = parent_rows.iloc[0]
        if pd.isna(parent_row[seller_col]) or str(parent_row[seller_col]).strip() == "":
            continue

        child_idx      = df.index[df[dup_col] == parent_id]
        total_updated += len(child_idx)

        for col in cols_to_update:
            df.loc[child_idx, col] = parent_row[col]
        df.loc[child_idx, "remarks"] = "Details are added by script"

    df.to_csv(output_path, index=False)

    if total_updated > 0:
        logger.info(f"{total_updated} duplicates updated")


# ──────────────────────────────────────────────────────────────────────────── #
#  Path builder                                                                 #
# ──────────────────────────────────────────────────────────────────────────── #

def _build_csv_path(base_path, category, main_subcategory, subcategory):
    """
    Build the full file path to the CSV for a given category/subcategory.

    Path format:
      {base_path}/{category}/products/{main_subcategory}/{subcategory}.csv
      or if no main_subcategory:
      {base_path}/{category}/products/{subcategory}.csv

    Args:
        base_path:        Root data directory.
        category:         Category folder name.
        main_subcategory: Parent subcategory (may be NaN if not applicable).
        subcategory:      Subcategory folder name.

    Returns:
        Full file path string.
    """
    path = os.path.join(base_path, category, "products")
    if pd.notna(main_subcategory):
        path = os.path.join(path, main_subcategory)
    return os.path.join(path, f"{subcategory}.csv")


# ──────────────────────────────────────────────────────────────────────────── #
#  Per-row processing                                                           #
# ──────────────────────────────────────────────────────────────────────────── #

def _apply_details_to_df(df, row_id, details):
    """
    Write extracted seller details back into the correct row of the dataframe.

    Args:
        df:      The product dataframe to update.
        row_id:  The 'id' value of the row to update.
        details: Dict of seller details returned by SellerDetailExtractor.
    """
    df.loc[df["id"] == row_id, [
        "seller_id",
        "seller_link",
        "seller_link_complete",
        "partial_detail_extraction_status",
        "partial_detail_extraction_url",
    ]] = [
        str(details["seller_id"]),
        str(details["seller_link"]),
        str(details["seller_link_complete"]),
        str(details["partial_detail_extraction_status"]),
        str(details["partial_detail_extraction_url"]),
    ]


def _process_rows(logger, config, extractor, categories_db, df, file_path, c):
    """
    Iterate over all unprocessed rows in a subcategory CSV and extract
    seller details for each one.

    Rows are considered unprocessed if:
      - seller_id is empty
      - is_active == 1
      - partial_detail_extraction_status == 'NEW'

    Results are flushed to CSV every BATCH_SIZE records to avoid data
    loss if the script crashes mid-run.

    Args:
        logger:        Logger instance.
        config:        Config module with BATCH_SIZE and other settings.
        extractor:     SellerDetailExtractor instance.
        categories_db: CategoryRepository for status updates.
        df:            The product dataframe being processed.
        file_path:     Path to the CSV file (for periodic saves).
        c:             The category row dict from the database.

    Returns:
        The updated dataframe with seller details filled in.
    """
    category         = c["category_sanitized"]
    main_subcategory = c["main_subcategory_sanitized"]
    subcategory      = c["subcategory_sanitized"]

    filtered = df[
        (df["seller_id"].isna() | (df["seller_id"] == ""))
        & (df["is_active"] == 1)
        & (df["partial_detail_extraction_status"] == "NEW")
    ]

    unsaved_count   = 0
    total_processed = 0

    try:
        for _, row in filtered.iterrows():
            details = extractor.extract_seller_details(
                row["id"],
                row["product_link"],
                config.API_POLL_INTERVAL_MINUTES,
                config.CHALLENGE_URL_REDIRECTION_MAX_WAIT,
            )

            if (
                details
                and details["seller_id"] is not None
                and details["partial_detail_extraction_status"] != "NEW"
            ):
                _apply_details_to_df(df, row["id"], details)
                unsaved_count += 1

            total_processed += 1

            # Save to disk every BATCH_SIZE successfully extracted records
            if unsaved_count == config.BATCH_SIZE:
                df.to_csv(file_path, index=False)
                logger.info(
                    f"{BOLD}id: {c['id']} — saved {config.BATCH_SIZE} records "
                    f"for {subcategory} / {main_subcategory} / {category}. "
                    f"Total processed: {total_processed}{RESET}\n"
                )
                unsaved_count = 0

    except Exception as e:
        logger.error(f"Row processing error: {e.__class__.__name__} {e}")
        categories_db.update_category(id=c["id"], status="NEW")
        logger.info(f"{subcategory} of {category} reset to NEW (row processing exception)")

    finally:
        # Always save any remaining unsaved rows before exiting
        if unsaved_count > 0:
            df.to_csv(file_path, index=False)

    return df


# ──────────────────────────────────────────────────────────────────────────── #
#  Per-category processing                                                      #
# ──────────────────────────────────────────────────────────────────────────── #

def _process_category(logger, config, extractor, categories_db, base_path, c):
    """
    Process all unextracted rows in a single subcategory CSV.

    Marks the category as IN_PROGRESS in the database before starting,
    then sets it to COMPLETED or back to NEW depending on whether all
    rows were successfully processed.

    Args:
        logger:        Logger instance.
        config:        Config module.
        extractor:     SellerDetailExtractor instance.
        categories_db: CategoryRepository for database status updates.
        base_path:     Root data directory.
        c:             Category row dict from the database.
    """
    category         = c["category_sanitized"]
    main_subcategory = c["main_subcategory_sanitized"]
    subcategory      = c["subcategory_sanitized"]
    file_path        = _build_csv_path(base_path, category, main_subcategory, subcategory)

    categories_db.update_category(
        id=c["id"],
        status="IN_PROGRESS",
        retries=c["retries"] + 1,
        started_at=date_util.get_current_time_utc(),
    )

    logger.info(
        f"{BOLD}Processing id: {c['id']} | "
        f"{subcategory} / {main_subcategory} / {category}{RESET}"
    )

    df = pd.read_csv(file_path)
    df = _process_rows(logger, config, extractor, categories_db, df, file_path, c)

    # Check if any rows are still unprocessed after the run
    remaining = df[
        (df["is_active"] == 1)
        & (df["partial_detail_extraction_status"] == "NEW")
    ]

    if remaining.empty:
        update_duplicates(logger, df, file_path)
        categories_db.update_category(
            id=c["id"],
            status="COMPLETED",
            completed_at=date_util.get_current_time_utc(),
        )
        logger.info(f"{subcategory} of {category} → COMPLETED")
    else:
        categories_db.update_category(id=c["id"], status="NEW")
        logger.info(
            f"{subcategory} of {category} → reset to NEW "
            f"({len(remaining)} records still unprocessed)"
        )


# ──────────────────────────────────────────────────────────────────────────── #
#  Completion check                                                             #
# ──────────────────────────────────────────────────────────────────────────── #

def _check_all_complete(logger, categories_db, instance_id, stage):
    """
    Check whether all categories for this instance have been completed.

    Called when get_active_categories returns an empty list.
    If incomplete categories exist, logs them for manual review.

    Args:
        logger:        Logger instance.
        categories_db: CategoryRepository instance.
        instance_id:   The current scraper instance ID.
        stage:         Pipeline stage name (e.g. 'seller_extraction').

    Returns:
        True in all cases — the caller should stop the loop and let
        the operator review any incomplete items.
    """
    incomplete = categories_db.get_incomplete_categories(instance_id, stage)

    if not incomplete:
        logger.info(f"{BOLD}All subcategories completed for instance {instance_id}.{RESET}")
        return True

    logger.info(f"{BOLD}Incomplete subcategories — manual review required:{RESET}")
    for row in incomplete:
        logger.info(
            f"  Category: {row['category_sanitized']} | "
            f"Subcategory: {row['subcategory_sanitized']} | "
            f"Status: {row['status']} | "
            f"Retries: {row['retries']}"
        )
    return True


# ──────────────────────────────────────────────────────────────────────────── #
#  Main entry point                                                             #
# ──────────────────────────────────────────────────────────────────────────── #

def add_seller_details():
    """
    Main entry point for the partial seller scraper.

    Reads config from command-line argument, sets up the logger,
    database connection, and Chrome driver, then loops through
    active categories extracting seller details until all are done.

    Usage:
        python partial_seller_scraper.py config.py
    """
    config      = configuration.load_config(sys.argv)
    base_path   = config.BASE_PATH
    instance_id = config.INSTANCE_ID
    stage       = config.STAGE

    log_path = os.path.join(base_path, "logs", "partial_seller")
    logger   = custom_logger.setup_rotating_logger(
        log_path, log_name=f"scraper{instance_id}.log"
    )

    db             = None
    driver_manager = None

    try:
        driver_manager = ChromeDriverManager(
            logger,
            config.CHROMEDRIVER_PATH,
            headless=config.HEADLESS,
            user_data_dir=None,
            disable_imgs=True,
        )

        if config.KILL_STALE_CHROME:
            driver_manager.kill_stale_chrome()

        extractor     = SellerDetailExtractor(logger=logger, driver_manager=driver_manager)
        db            = MySQL(logger=logger)
        categories_db = CategoryRepository(db, logger=logger)

        while True:
            try:
                categories = categories_db.get_active_categories(
                    instance_id, stage, config.SUBCATEGORY_RETRIES
                )

                if not categories:
                    if _check_all_complete(logger, categories_db, instance_id, stage):
                        break
                    continue

                for c in categories:
                    try:
                        _process_category(
                            logger, config, extractor, categories_db, base_path, c
                        )
                    except Exception as e:
                        logger.error(
                            f"Unhandled error for category id {c['id']}: "
                            f"{e.__class__.__name__} {e}"
                        )

            except Exception as e:
                logger.error(f"Main loop error: {e.__class__.__name__} {e}")

    except Exception as e:
        logger.error(f"Startup error: {e.__class__.__name__} {e}")

    finally:
        logger.info("Cleaning up...")
        if db:
            db.close_connection()
        if driver_manager:
            driver_manager.close()


if __name__ == "__main__":
    add_seller_details()
