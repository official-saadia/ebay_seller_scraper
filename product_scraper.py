from urllib.parse import urlparse, parse_qs
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
import time
import pandas as pd
import os
import time
import configuration
import sys
import custom_logger 
from db.mysql import MySQL
from db.categories import CategoryRepository
import date_util
from chrome_driver_manager import *

config = configuration.load_config(sys.argv)

CHROMEDRIVER_PATH = config.CHROMEDRIVER_PATH
BASE_PATH = config.BASE_PATH
total_records = 0
total_scraped = 0
MAX_PRODUCTS_PER_CATEGORY = 30_000
current_url = None 
subcategory_remarks = None
CHALLENGE_URL = "https://www.ebay.co.uk/splashui"

def accept_cookies():
    try:
        WebDriverWait(driver, 7).until(
            EC.element_to_be_clickable((By.XPATH, "//button[contains(text(),'Accept')]"))
        ).click()
        logger.info("✅ Cookies accepted.")
    except:
        pass
def wait_for_element(selector, by=By.CSS_SELECTOR, timeout=10):
    try:
       return WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((by, selector))
    )
    except:
        pass 

def wait_for_element_with_exception(selector, by=By.CSS_SELECTOR, timeout=10):
    return WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((by, selector))
    )

def extract_page_number(url):
    """
    Extracts the page number from an eBay URL using the '_pgn' parameter.
    Returns '1' if the parameter is not found.
    """
    parsed_url = urlparse(url)
    query_params = parse_qs(parsed_url.query)
    return query_params.get('_pgn', ['1'])[0]

def write_data_to_csv(products: list[dict], csv_path: str) -> bool:
    global total_scraped
    global subcategory_retries
    """
    Appends product data to a CSV file.
    - Checks for duplicates based on 'page', 'product_name', and 'product_link'.
    - If a duplicate is found, sets 'duplicate_of' to the existing record's ID.
    - Automatically assigns a unique ID to each new product.
    
    Returns True if data is written successfully, False otherwise.
    """
    
    if not products:
        return False

    try:
        # Load existing data if CSV exists
        if os.path.exists(csv_path):
            existing_df = pd.read_csv(csv_path)
        else:
            existing_df = pd.DataFrame(columns=[
                "id", "category", "main_subcategory", "page", 
                "product_name", "product_link", 
                "duplicate_of", "is_active", "is_detail_extracted",
                "seller_id", "seller_link", "seller_link_complete","partial_detail_extraction_status",
                "partial_detail_extraction_url", "remarks"
            ])

        next_id = existing_df["id"].max() + 1 if not existing_df.empty else 1

        new_rows = []
        for product in products:
            normalized_link = str(product['product_link']).strip().lower()
            product_page = str(product['page'])
            product_name = str(product['product_name']).strip().lower()

            # Match rows with same product_link
            matches = existing_df[
                existing_df['product_link'].str.strip().str.lower() == normalized_link
            ]

            # Case 1: Exact match (link and page) → skip
            if not matches.empty:
                duplicate_id = int(matches['id'].iloc[0])

                exact_match = matches[
                    # (matches['page'].astype(str) == str(product_page)) &
                    (matches["product_name"].astype(str).str.strip().str.lower()  == product_name)
                ]

                if not exact_match.empty:
                    logger.warning(f"Skipped duplicate (same page + link) page: {product_page} | link: {normalized_link} | name: {product_name}")
                    continue  # Don't add this row

            else:
                duplicate_id = 0

            # Prepare and add new row
            new_row = product.copy()
            new_row["id"] = int(next_id)
            new_row["duplicate_of"] = duplicate_id
            if duplicate_id != 0:
                new_row["is_active"] = 0
            next_id += 1

            new_rows.append(new_row)

        # Create a DataFrame from the new rows
        new_df = pd.DataFrame(new_rows)

        # Append to existing data
        final_df = pd.concat([existing_df, new_df], ignore_index=True)
        
        # Save to CSV
        final_df.to_csv(csv_path, index=False)
        logger.info(f"✅ Saved {len(new_df)} products to '{os.path.basename(csv_path)}'\n")

        # categories_df.at[subcategory_index, "last_processed_link"] = current_url
        total_scraped = total_scraped  + len(new_rows)
        # categories_df.at[subcategory_index, "total_scraped"] = total_scraped
        # categories_df.to_csv(categories_filename, index=False)
        return True

    except Exception as e:
        raise Exception(f"❌ Failed to write data to CSV: {e}")
       
params_to_add = {
    '_dmd': '1',
    'mag': '1',
    'rt': 'nc'
}

def scrape_subcategory(subcategory, subcategory_url, last_traversed_url,  category, main_subcategory, filename):
    logger.info(f"{BOLD}Scraping subcategory: {subcategory} of category {category} & total scraped: {total_scraped}{RESET}")

    global total_records
    global current_url
    current_url = last_traversed_url

    for key, value in params_to_add.items():
        if f'{key}=' not in current_url:
            if '?' in current_url:
                current_url += f'&{key}={value}'
            else:
                current_url += f'?{key}={value}'

    page = extract_page_number(current_url)
    products = []
 
    global subcategory_remarks
   
    is_limit_reached = False
    last_traversed_url = None
    max_repeats = 2

    driver.get(current_url)
    time.sleep(1)
    accept_cookies()
    resolved_key = None
    selectors = {
                ".brwrvr__item-results": "li.brwrvr__item-card.brwrvr__item-card--list .brwrvr__item-card__signals .bsig.brw-signal.bsig--header a",
                ".srp-results": "ul.srp-results li.s-card a.su-link"
            }

    for key, selector in selectors.items():
        elements = driver.find_elements(By.CSS_SELECTOR, selector)
        if elements:
            resolved_key = key  
            break

    total_records = wait_for_element(".brw-controls__filters > .brw-controls__count", By.CSS_SELECTOR, 5) 
    if total_records:
        total_records = total_records.text

    while True:
        if not driver.current_url.startswith(subcategory_url) and not driver.current_url.startswith(CHALLENGE_URL):
            subcategory_remarks = f"Not a valid url: {driver.current_url}"
            current_url = last_traversed_url
            logger.info(subcategory_remarks)
            raise Exception(subcategory_remarks)

        logger.info(f"🔄 Scraping page {page} with URL: {current_url}")

        # 3. Wait for at least one listing
        try:
            wait_for_element_with_exception(resolved_key, By.CSS_SELECTOR, 5)
            logger.info(f"✅ Listings loaded for subcategory: {subcategory} of category {category} & total scraped: {total_scraped} & total records found: {total_records}")
        except Exception as e:
            if int(page) > 167:
                 subcategory_remarks = f"{page} is the last page"
                 logger.info(subcategory_remarks)
                 return
            else:
                if int(page) < 167:
                    notice_div =  wait_for_element(".page-notice__main span", By.CSS_SELECTOR, 2)
                    if notice_div:
                        txt = notice_div.text.strip().lower()
                        if "0 results found" in txt:
                            subcategory_remarks = f"{page} is the last page with notice {notice_div.text}"
                            logger.info(subcategory_remarks)
                            return        
                i = 1
                retries = 3
                page_reloaded = False
                while ( i <= retries):
                    driver.refresh()
                    time.sleep(4)
                    if wait_for_element(resolved_key, By.CSS_SELECTOR, 5):
                        logger.info(f"Page reloaded") 
                        page_reloaded = True
                        break
                    else:
                        logger.info(f"Page refreshed: {i}") 
                        i = i + 1  
                if not page_reloaded: 
                    last_page = wait_for_element(".gf-legal", By.CSS_SELECTOR, 2)
                    if last_page:
                            subcategory_remarks = f"{page} is the last page"
                            logger.info(subcategory_remarks)
                            return     
                    subcategory_remarks = f"Products are not loaded on page: {page}"
                    logger.info(subcategory_remarks)
                    raise Exception(subcategory_remarks)        

        #time.sleep(1)
        try:
            
            # 5. Scrape listings
            productsTraversed = driver.find_elements(By.CSS_SELECTOR, selectors[key])
            logger.info(f"🔍 Found {len(productsTraversed)} products.")
           

            for product in productsTraversed:
                try:
                    if key == ".srp-results":
                       span = product.find_element(By.CSS_SELECTOR, "span.su-styled-text")
                       product_name = span.text.strip()
                    else:    
                        product_name = product.text
                    product_link = product.get_attribute("href").split("?")[0]
                    products.append({
                        "id": 0,
                        "category": category,
                        "main_subcategory": main_subcategory,
                        "page": page,
                        "product_name": str(product_name).replace(";", " ").replace("," , ""),
                        "product_link": product_link, 
                        "duplicate_of": 0,
                        "is_active": 1,
                        "is_detail_extracted": 0,
                        "seller_id": None,
                        "seller_link": None,
                        "seller_link_complete": None,
                        "partial_detail_extraction_status" : "NEW",
                        "partial_detail_extraction_url" : None,
                        "remarks": None
                    })

                    if len(products) >= MAX_PRODUCTS_PER_CATEGORY:
                        logger.info(f"Reached {MAX_PRODUCTS_PER_CATEGORY} item limit.")
                        is_limit_reached = True
                        break
                        
                except Exception as e:
                    logger.error(str(e))
                    raise Exception(str(e))

                if len(products) >= MAX_PRODUCTS_PER_CATEGORY:
                    break
        except Exception as e:
            logger.error(str(e))
            raise Exception(str(e))
        finally:
            if products:
                if write_data_to_csv(products, filename):
                    products = []
                    time.sleep(1)
            
        if is_limit_reached == True:
            subcategory_remarks = f"Reached {MAX_PRODUCTS_PER_CATEGORY} item limit."
            logger.info(subcategory_remarks)
            return
        
        try:
            next_btn = driver.find_elements(By.CSS_SELECTOR, "a.pagination__next")

            if next_btn:
                next_btn = next_btn[0];
                if next_btn.get_attribute("aria-disabled") is not None:
                    is_disabled = next_btn.get_attribute("aria-disabled") == "true"
                    if is_disabled:
                        subcategory_remarks = f"{page} is the last page"
                        logger.info(subcategory_remarks)
                        break
                    
                else:
                    time.sleep(1)
                    next_btn.click()
                    time.sleep(1)

                    if current_url == last_traversed_url:
                        repeat_count += 1
                        if repeat_count >= max_repeats:
                            subcategory_remarks = f"Pagination stuck at page: {page}"
                            logger.info(subcategory_remarks)
                            break
                    else:
                        repeat_count = 0  # reset counter when page changes
                        last_traversed_url = current_url

                    current_url = driver.current_url
                    page = extract_page_number(current_url)    
            else:
                subcategory_remarks = f"{page} is the last page"
                logger.info(subcategory_remarks)
                break
                   
        except Exception as e:
            logger.error(str(e))
            raise Exception(str(e))
        finally:
            if products:
                if write_data_to_csv(products, filename):
                    products = []    

BOLD = "\033[1m"
RESET = "\033[0m"  

log_path = BASE_PATH + '/logs/products'  # Change to your desired log folder
logger = custom_logger.setup_rotating_logger(log_path, log_name=f"products_scrapper{config.INSTANCE_ID}.log")

instance_id = config.INSTANCE_ID
stage = config.STAGE
driver_manager = None
db = None
try:

    driver_manager = ChromeDriverManager(logger, CHROMEDRIVER_PATH, headless=config.HEADLESS)
    
    db = MySQL(logger=logger)

    categories_db = CategoryRepository(db, logger=logger)

    while(True):
        try:
            categories = categories_db.get_active_categories (instance_id, stage, config.SUBCATEGORY_MAX_RETRIES)
            try:   
                if len(categories) == 0:
                    incomplete_categories = categories_db.get_incomplete_categories(instance_id, stage)
                    if len(incomplete_categories) == 0:
                        logger.info(f"{BOLD}Products scraped for all the subcatgories for the instance {instance_id}{RESET}")   
                        break;             
                    else:
                        logger.info(f"{BOLD}Please check the following incomplete subcategories{RESET}")
                        for row  in incomplete_categories:
                            category = row['category_sanitized']
                            subcategory = row["subcategory_sanitized"]
                            logger.info(f"Category: {category} | subcategory: {subcategory} | status : {row['status']} | retries: {row['retries']}")
                        break;  

                for c in categories:
                    category = c['category_sanitized']
                    main_subcategory = c["main_subcategory_sanitized"]
                    subcategory = c["subcategory_sanitized"]

                    if c["total_scraped"] > 0:
                        total_scraped = c["total_scraped"]
                    else:
                        total_scraped = 0  

                    if c["last_processed_link"] != "" and c["last_processed_link"].startswith(c["subcategory_link"]):
                        link = c["last_processed_link"]
                    else:
                        link = c["subcategory_link"]

                    path = BASE_PATH + category + f"/products"
                    
                    if main_subcategory != "":
                        path += "/" + main_subcategory

                    os.makedirs(path, exist_ok=True)  

                    file = path +"/"+ subcategory   + ".csv" 
                    categories_db.update_category(id=c["id"], status="IN_PROGRESS", retries=c["retries"] + 1,
                                            started_at=date_util.get_current_time_utc()
                    )
                    driver = driver_manager.launch() 

                    scrape_subcategory(subcategory, c["subcategory_link"], link, category, main_subcategory, file)
                    if total_scraped > 0:
                        categories_db.update_category(
                                    id=c["id"],
                                    status="COMPLETED",
                                    remarks=subcategory_remarks,
                                    completed_at=date_util.get_current_time_utc(),
                                    last_processed_link=current_url,
                                    total_records=total_records,
                                    total_scraped=total_scraped
                        )
                    else:
                        logger.info("Due to some issue 0 items are scraped so reseting it to new")
                        categories_db.update_category(
                                id=c["id"],
                                status="NEW",
                                remarks=subcategory_remarks,
                                completed_at=date_util.get_current_time_utc(),
                                last_processed_link=current_url,
                                total_records=total_records,
                                total_scraped=total_scraped
                            )

                    driver_manager.close() 

            except Exception as e:
                logger.error(str(e))
                categories_db.update_category(
                                id=c["id"],
                                status="NEW",
                                remarks=subcategory_remarks,
                                completed_at=date_util.get_current_time_utc(),
                                last_processed_link=current_url,
                                total_records=total_records,
                                total_scraped=total_scraped
                            )
            finally:
                driver_manager.close() 
        except Exception as e:
            logger.error(str(e))
except Exception as e:
    logger.error(str(e))
finally:
    driver_manager.close()
    db.close_connection()  