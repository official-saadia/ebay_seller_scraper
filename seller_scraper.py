import logging
import os
import pandas as pd
import time
import csv
import random
from datetime import datetime, timezone, timedelta
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import NoSuchElementException
from selenium.common.exceptions import TimeoutException, WebDriverException, SessionNotCreatedException
from extract_uinque_sellers import *
from captcha_solver import H_CAPTCHA_SOLVER
from urllib.parse import urlparse, parse_qs, unquote
import configuration
import sys
import custom_logger
from db.mysql import MySQL
from db.categories import CategoryRepository
import date_util
from chrome_driver_manager import *
import phash_generator 
from rapidfuzz import fuzz
from urllib3.exceptions import MaxRetryError

config = configuration.load_config(sys.argv)

CHROMEDRIVER_PATH = config.CHROMEDRIVER_PATH

BASE_PATH = config.BASE_PATH

ITEMS_SOLD_THRESHOLD = 150000
CAPTCHA_POLL_INTERVAL_MINUTES = config.CAPTCHA_POLL_INTERVAL_MINUTES
captcha_solved = None
CHALLENGE_URL = "https://www.ebay.co.uk/splashui/challenge"
CAPTCHA_URL = "https://www.ebay.co.uk/splashui/captcha"
seller_info_to_extract = {
    "location": "location",
    "member since": "member_since",
    "seller": "seller",
    "business name": "business_name",
    "first name": "seller_username_from_details",
    "surname": "surname",
    "address": "business_address",
    "phone number": "phone",
    "email": "email",
    "vat number": "vat_number",
    "crn": "crn"
}


# Accept cookies
def accept_cookies():
    try:
        WebDriverWait(driver, 2).until(
            EC.element_to_be_clickable((By.XPATH, "//button[contains(text(),'Accept')]"))
        ).click()
        logger.info("✅ Cookies accepted.")
    except:
        pass

def parse_sold_items(value):
    if isinstance(value, str):
        value = value.strip().upper()
        if "K" in value:
            return float(value.replace("K", "")) * 1000
        elif "M" in value:
            return float(value.replace("M", ""))  * 1_000_000
        else:
            return float(value)
    return float(value) 

def write_to_csv(records, filename='data.csv',  mode='w', newline='', encoding='utf-8'):
    with open(filename, 'a', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, fieldnames=records[0].keys())
        writer.writeheader()
        writer.writerows(records)

def extract_key_value(text):
    if ":" in text:
        key, value = text.split(":", 1)
        normalized_key = key.strip().lower()
        normalized_value = value.strip()
        if normalized_key in seller_info_to_extract:
             return seller_info_to_extract[normalized_key], normalized_value
    return None, None  # If not matched

def write_data_to_csv(data: list[dict], csv_path: str) -> bool:
    """
    Appends data to a CSV file. Returns True if data is written successfully.
    """
    if not data:
        return False

    new_df = pd.DataFrame(data)

    try:
        if os.path.exists(csv_path):
            new_df.to_csv(csv_path, mode='a', header=False, index=False)
        else:
            new_df.to_csv(csv_path, index=False)
            logger.info(f"📁 Saved {len(data)} seller details to '{csv_path}'")
        return True

    except Exception as e:
        logger.error(f"Failed to write data: {e}")
        return False
    
def wait_for_element(selector, by=By.CSS_SELECTOR, timeout=15):
    return WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((by, selector))
    )

def wait_for_element_silently(selector, by=By.CSS_SELECTOR, timeout=10):
    try:
       return WebDriverWait(driver, timeout).until(
        EC.presence_of_element_located((by, selector))
    )
    except:
        pass 

def extract_ru_param(url: str) -> str:
    """
    Extracts and decodes the 'ru' query parameter from a given URL.
    
    :param url: The full URL containing the 'ru' parameter.
    :return: Decoded URL string or an empty string if 'ru' not found.
    """
    parsed_url = urlparse(url)
    query_params = parse_qs(parsed_url.query)
    ru_encoded = query_params.get("ru", [""])[0]
    return unquote(ru_encoded.strip())

def add_seller_to_sellers(details, saved_seller_details):
    items_sold = float(details["items_sold_num"])
    seller_id = str(details["seller_id"]).strip()
    location = str(details.get("location", "")).strip()
    seller_username = str(details["seller_username"]).strip()

    if (
        ((items_sold >= ITEMS_SOLD_THRESHOLD and location) or (0 < items_sold < ITEMS_SOLD_THRESHOLD))
        and seller_id and seller_username
        and not saved_seller_details
    ):
        sellers[seller_id] = details
      

def update_details(details, remarks, items_sold=0, is_detail_extracted=1, sleep_time=0):
    details["remarks"] =  remarks
    details["is_detail_extracted"]  = is_detail_extracted
    if items_sold < 0:
        details["items_sold"] = -1  
        details["items_sold_num"] = -1          
    logger.info(f"Details Extracted: {details}\n")
    time.sleep(sleep_time)

def extract_seller_id(details, seller_details):
    sd_txt = seller_details[0].text.strip()
    if sd_txt != "":
        seller_id = sd_txt.replace(" ", "").split("(", 1)[0].lower()
        logger.info(f"Seller Id: {seller_id}")
        details["seller_id"] = seller_id
        return seller_id
    return None

def get_current_time_utc():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def isNotEmpty(value):
    return value and pd.notna(value) and value != ""

def extract_business_details(id, page, product_url, product_title,  seller_id, seller_url, seller_detail_extracted_from, duplicate_of):
    global captcha_solved
    
    details = {
        "id": id,
        "page" : page,
        "product_link": product_url,
        "seller_username": None,
        "seller_link": None,
        "items_sold": 0,
        "items_sold_num": 0,
        "location": None,
        "member_since": None,
        "seller": None,
        "seller_username_from_details": None,
        "business_name": None,
        "business_address": None,
        "phone": None,
        "email": None,
        "vat_number": None,
        "crn": None,
        "seller_id": None,
        "source_row_id": None,
        "is_detail_extracted": 0, 
        "created_at" : get_current_time_utc(),
        "remarks": None,
        "duplicate_of": duplicate_of
    }
   
    saved_seller_details = {}
    is_detail_extracted = 0
    is_partial_detail_extracted = False
    try:
        if(product_url == seller_detail_extracted_from and 
           isNotEmpty(seller_id) and isNotEmpty(seller_url)):
                is_partial_detail_extracted = True
                details["seller_id"] = seller_id
        else:    
            driver.get(product_url)
            accept_cookies()
            seller_url = None
            seller_logo = None
            seller_id = None
        
            if driver.current_url.startswith(CHALLENGE_URL):
                try:
                    wait_for_element(".ux-action-avatar", 7)
                except:
                    pass    
                if driver.current_url.startswith(CHALLENGE_URL):
                    logger.info(f"Couldn't extract seller details because current url is {driver.current_url}")
                    return details 
                  
        if not is_partial_detail_extracted:
            sold_out = driver.find_elements(By.CSS_SELECTOR, "div.x-prp-main-container > div.x-prp-alert > section > div.page-notice__main > h2 > span");
            if sold_out:
                sold_out_txt = "currently sold out"
                if sold_out[0].text.lower() == sold_out_txt:
                    update_details(details, sold_out_txt, -1)
                    return details
            
            missing_page = driver.find_elements(By.CSS_SELECTOR, "#wrapper > div.error-page-v2 > div.error-header-v2 > div.error-header-v2__content > div.error-header-v2__text-content > h1")
            if missing_page:
                if missing_page[0].text.lower().startswith("looks like this page is missing"):
                    update_details(details,  missing_page[0].text, -1)
                    return details 
            
            discountinued_products = driver.find_elements(By.CSS_SELECTOR, "div.vim.d-statusmessage  div.ux-layout-section__textual-display--statusMessage > span")
            if discountinued_products:
                discountinued_products_msg = discountinued_products[0].text.strip()
                if discountinued_products_msg.lower().startswith("this listing was ended by the seller"):
                    originial_listing_found = driver.find_elements(By.CSS_SELECTOR, "div.x-item-condensed-card__message > button.fake-link--action")
                    if originial_listing_found:
                        txt = originial_listing_found[0].text.strip()
                        if txt.lower().startswith("see original listing"):
                            originial_listing_found[0].click()
                        else:    
                            update_details(details, discountinued_products_msg, -1)
                            return details 
                    else:
                        update_details(details, discountinued_products_msg, -1)
                        return details 

           
            try:
                seller_logo = driver.find_element(By.CSS_SELECTOR, ".ux-action-avatar")
                if seller_logo:
                    try:
                        a_tag = seller_logo.find_element(By.TAG_NAME, "a")
                        href = a_tag.get_attribute("href")
                        seller_url = href.strip()
                    except NoSuchElementException:
                        logger.warning("No seller profile link found")
            except NoSuchElementException:
                if driver.current_url != product_url and driver.current_url.startswith("https://www.ebay.co.uk/b/bn"):
                    errorMsg =  f"Couldn't find seller logo because product url is {product_url} and it is redirected to {driver.current_url}"
                    logger.error(errorMsg)
                    update_details(details, errorMsg, -1)
                    return details
                elif driver.current_url == product_url:
                    logger.error(f" Couldn't load seller logo for product url is {product_url} and loaded url {driver.current_url} are same.")
                else:
                     logger.error(f"Couldn't load seller logo for product url is {product_url} and loaded url {driver.current_url}")

            seller_details = driver.find_elements(By.CSS_SELECTOR, "div.x-sellercard-atf__info__about-seller span.ux-textspans")
            if seller_details:
                seller_id = extract_seller_id(details, seller_details)
            else:
                seller_details = driver.find_elements(By.CSS_SELECTOR, "div.x-sellercard-atf__data-item-wrapper span.ux-textspans")
                if seller_details:
                    seller_id = extract_seller_id(details, seller_details)

        
              
        if seller_id and seller_id in sellers:
            saved_seller_details = sellers[seller_id]
            if 0 < saved_seller_details["items_sold_num"] < ITEMS_SOLD_THRESHOLD or (
                saved_seller_details["items_sold_num"] >= ITEMS_SOLD_THRESHOLD
                and pd.notna(saved_seller_details["location"])
                and saved_seller_details["location"] != ""
            ):
                if seller_url:
                    base_url = seller_url.split("?", 1)[0]
                    if base_url == saved_seller_details["seller_link"]:
                        logger.info(f"Seller url {base_url} and saved url {saved_seller_details["seller_link"]} matched")
                
                
                logger.info(f"seller id {seller_id} found in saved sellers so populating details from {saved_seller_details}")
                for key, value in saved_seller_details.items():
                    if key not in {"id", "page", "product_link", "is_detail_extracted", "source_row_id", "created_at", "seller_id", "duplicate_of"}:
                        details[key] = value

                if pd.notna(details["items_sold"]) and details["items_sold"]:
                    details["items_sold_num"] = parse_sold_items(details["items_sold"])     

                details["source_row_id"] = saved_seller_details["id"]
                update_details(details, "")
                return details 
            
        if is_partial_detail_extracted:
            driver.get(seller_url) 
            if driver.current_url.startswith(CHALLENGE_URL):
                wait_for_element_silently("div.str-seller-card__store-name")  
                if driver.current_url.startswith(CHALLENGE_URL):
                    logger.info(f"Couldn't extract seller details because current url is {driver.current_url}")
                    return details    
            else: 
                accept_cookies()
                zero_results_found = driver.find_elements(By.CSS_SELECTOR, "div.srp-controls__control.srp-controls__count > h1.srp-controls__count-heading")
                if zero_results_found:
                    txt = zero_results_found[0].text.strip().lower()
                    if txt == "0 results":
                        error = f"Wrong seller page extracted: {txt}. So retrying this row with product url"
                        logger.error(error)
                        update_details(details, error, -1, -1)
                        return details
                else:
                    shop_not_found = driver.find_elements(By.CSS_SELECTOR, "body > section > div.page-notice__main > p")
                    if shop_not_found:
                        txt = shop_not_found[0].text.strip().lower()
                        if txt == "sorry, this shop was not found.":
                            error = f"Wrong seller page extracted: {txt}. So retrying this row with product url"
                            logger.error(error)
                            update_details(details, error, -1, -1)
                            return details    
                               
        page_loaded = driver.find_elements(By.CSS_SELECTOR, ".gf-legal")
        if not page_loaded:
            logger.info("Page not loaded")
            return details      
        
        if not is_partial_detail_extracted:   
            if seller_logo:
                if seller_url:
                    driver.execute_script(f"window.location.href = '{href}'")
                else:
                    seller_logo.click()      
            else:
                title = driver.find_element(By.CSS_SELECTOR,"div.x-prp-main-container > div.x-prp-cvip  h1  span.ux-textspans").text
                score = 0
                if driver.current_url == product_url:
                    score = 100
                else:
                    score = fuzz.token_sort_ratio(title, product_title)    
                if score > 50:    
                    try:
                        driver.find_element(By.CSS_SELECTOR, "div.x-prp-main-container > div.x-prp-main-container_row")
                    except:
                        logger.error("Couldn't find main product detail div to go to seller profile")    
                        update_details(details, "Couldn't find main product detail div to go to seller profile", -1)
                        return details 
                        
        try:
            # time.sleep(1)
            result = None
            if driver.current_url.startswith(CAPTCHA_URL):
                captcha_url = driver.current_url
                result = hc_solver.solve_hcaptcha(captcha_url)
                if  result == "already-solved":
                    update_details(details, "Captcha already solved. So retry record", -1, -2)
                    return details
                if result == "solved":
                    captcha_solved = True
                        
                    c_url = driver.current_url
                    logger.info(f"Captcha solved for {captcha_url}")
                    time.sleep(1)
                    if seller_url is None:
                        seller_url = extract_ru_param(captcha_url)
                        logger.info(f"Couldn't extract seller url from product detail page so extracted it from captcha url which is {seller_url}")
                        if not urlparse(c_url).query:
                            seller_url = seller_url.split('?', 1)[0]
                            logger.info(f"As captcha url has no query param so it is also removed from seller url {seller_url}")

                    if seller_url and seller_url == c_url:
                        logger.info(f"seller_url: {seller_url} and current_url: {c_url} matched so extracting seller details")
                    else:    
                        seller_username = driver.find_elements(By.CSS_SELECTOR, "div.str-seller-card__store-name > h1 > a")
                        logger.info(f"seller username {seller_username[0].text.lower()} and seller id {seller_id}")
                        if seller_username and seller_id and seller_username[0].text.lower() == seller_id:
                            logger.info(f"seller username {seller_username[0].text.lower()} and seller id {seller_id}")
                        else:
                            logger.error(f"seller_url: {seller_url} and current_url: {c_url} mismatched")
                            return details 
                elif result is None:
                    logger.error(f"Couldn't solve captcha solved for {driver.current_url}") 
                    return details
                elif result == "recaptcha solved":
                    logger.error(f"Recaptcha solved")
                    return details
                elif result == "recaptcha failed":
                    logger.error(f"Recaptcha failed")
                    return details
                
                    
            items_sold = 0
            s_username = None
            try:
                seller = wait_for_element("div.str-seller-card__store-name > h1 > a")
                s_username = seller.text
                details["seller_username"] = s_username
                details["seller_link"] = seller.get_attribute("href")
                parsed = s_username.replace(" ", "").split("(", 1)[0].lower()
                if is_partial_detail_extracted and seller_id !=  parsed:
                    error_msg = f"Seller's Ids mimatched: extracted seller id {seller_id} & seller id {parsed} on seller's profile mismatched. So retrying this row with product url"
                    logger.error(error_msg)
                    update_details(details, error_msg, -1, -1)
                    return details
               
            except TimeoutException:
                if s_username is None:
                    zero_results_found = driver.find_elements(By.CSS_SELECTOR, "div.srp-controls__control.srp-controls__count > h1.srp-controls__count-heading")
                    if zero_results_found:
                        txt = zero_results_found[0].text.strip().lower()
                        if txt == "0 results":
                            error = f"{txt}"
                            logger.error(error)
                            update_details(details, error, -1)
                            return details
                else:        
                    raise Exception(f"❌ Couldn't load seller details by div.str-seller-card__store-name > h1 > a")
            #seller = driver.find_element(By.CSS_SELECTOR, "div.str-seller-card__store-name > h1 > a")
            
            inventory_unavailable_msg = None
            inventory_unavailable = driver.find_elements(By.CSS_SELECTOR,".str-tabs__panel--active > div > section > div.page-notice__main > p")
            if inventory_unavailable:
                inventory_unavailable_msg = inventory_unavailable[0].text.strip().lower()
          #upstream connect error or disconnect/reset before headers. reset reason: connection termination

            try: 
                items_sold = driver.find_element(By.CSS_SELECTOR, "div.str-seller-card__store-stats-content  div[title*='items sold'] span, "
                                                                  "div.str-seller-card__store-stats-content  div[title*='item sold'] span, "
                                                                  "div.str-seller-card__store-stats > div > div:nth-child(2) > span")
                details["items_sold"] = items_sold.text
                if pd.notna(details["items_sold"]) and details["items_sold"]:
                    details["items_sold_num"] = parse_sold_items(details["items_sold"])   
            except NoSuchElementException:
                if s_username is None:
                    error = "Couldn't extract seller name from current page so retrying the record"
                    logger.error(error)
                    update_details(details, error, -1, -1)
                    return details
                logger.error(f"Items sold not found for seller {seller_id}")
                details["remarks"] =  f"Items sold not found for seller {seller_id}"

            #Only extract seller details if sold items >   SOLD_ITEMS_LIMIT  
            if(pd.notna(details["items_sold_num"]) and details["items_sold_num"] and details["items_sold_num"] >= ITEMS_SOLD_THRESHOLD):
                try: 
                    profile_link = driver.find_element(By.CSS_SELECTOR, "a.str-profile-link")
                    profile_link.click()
                    time.sleep(random.uniform(1, 2))
                except NoSuchElementException:
                    try:
                        visit_shop_link = driver.find_element(By.CSS_SELECTOR, "div.str-seller-card__buttons  a.str-store-link > span.str-store-link__text")
                        if visit_shop_link and visit_shop_link.text == "Visit Shop":
                            visit_shop_link.click()
                            time.sleep(random.uniform(1, 2))
                    except NoSuchElementException:        
                        logger.info("No profile link or visit shop link found")
            
                try:
                    #about_tab = driver.find_element(By.XPATH, '//div[@role="tab" and contains(@style, "About")]')
                    about_tab = wait_for_element('//div[@role="tab" and contains(@style, "About")]', By.XPATH, 10)
                    #about_tab = driver.find_element(By.XPATH, '//div[@role="tab" and contains(@style, "About")]')
                    # about_tab = driver.find_element(By.CSS_SELECTOR,  "#str-tab-tab2")
                    about_tab.click()
                    time.sleep(random.uniform(1, 2))

                    try:
                        seller = wait_for_element(".str-about-description__seller-info")
                    except TimeoutException:
                        page_notice = driver.find_elements(By.CSS_SELECTOR, "section > div.page-notice__main > p")
                        if page_notice:
                            page_notice_txt = page_notice[0].text
                            if page_notice_txt and page_notice_txt.lower().startswith("the seller is away until"):
                                update_details(details, "There is no data in about tab. Notice: " + page_notice_txt)
                                add_seller_to_sellers(details, saved_seller_details)
                                return details
                        
                        if inventory_unavailable_msg and  inventory_unavailable_msg.startswith('this shop has no inventory available in your location'):
                            update_details(details, inventory_unavailable_msg)
                            add_seller_to_sellers(details, saved_seller_details)
                            return details
                        else:    
                            raise Exception(f"❌ Couldn't extract seller details from about tab")
                    
                    try:
                        span_selectors = [
                            ".str-about-description__seller-info > span",
                            ".str-business-details__seller-info > span"  
                        ]

                        for selector in span_selectors:
                            for span in driver.find_elements(By.CSS_SELECTOR, selector):
                                text = span.text.strip()
                                if text and ":" in text:
                                    key, value = extract_key_value(text)
                                    if key and value:
                                        if key == "surname" and details.get("seller_username_from_details"):
                                            details["seller_username_from_details"] += " " + value
                                        else:
                                            details[key] = value
                            
                        # time.sleep(1)
                        
                        is_detail_extracted = 1
                    except Exception as e:
                        logger.error("Element not found " + str(e))
                except Exception as e:
                    logger.error("Couldn't find about tab")  
            else:
                is_detail_extracted = 1
            
        except Exception as e:
            logger.error("⚠️ No business seller info found" + e)

    except Exception as e:
        is_detail_extracted = 0
        logger.error(f"❌ Failed to load {product_url} & current url is {driver.current_url}")
                
    if driver.current_url.startswith(CAPTCHA_URL):
        is_detail_extracted = 0
        # result = solve_hcaptcha(driver,driver.current_url,  logger)
        # if result:
        #     logger.error(f"Captcha solved for {driver.current_url}")
        # else:
        #     logger.error(f"Couldn't solve captcha solved for {driver.current_url}")    
        logger.error(f"Captcha found")
        time.sleep(random.uniform(1, 2))

    details["is_detail_extracted"]  = is_detail_extracted

    add_seller_to_sellers(details, saved_seller_details)
    logger.info(f"Details Extracted: {details}\n")
    return details

def mark_processed(product_df, ids_to_update):
    product_df.loc[product_df['id'].isin(ids_to_update), 'is_detail_extracted'] = 1
    

def write_and_mark(data, output_file, df_products, ids_to_update, input_file):
    if data:
        matched_seller_rows = []
        duplicate_rows = []
        for d in data:
            if d["seller_id"]:
                if("is_detail_extracted" in d):
                    d.pop("is_detail_extracted", None)
                else:    
                    if d["items_sold_num"] >= 0:
                        matches = df_products[
                            (df_products["seller_id"].notna()) & 
                            (df_products["seller_id"].astype(str).str.strip() != "") &
                            (df_products["seller_id"] == d["seller_id"]) &
                            (df_products["id"] != d["id"]) &
                            (df_products["is_detail_extracted"] == 0) 
                        ]
                        if not matches.empty:
                            for _, row in matches.iterrows():
                                m_row = d.copy()
                                m_row["id"] = row["id"]
                                m_row["page"] = row["page"]
                                m_row["product_link"] = row["product_link"]
                                m_row["source_row_id"] = d["id"]
                                m_row["duplicate_of"] = row["duplicate_of"]
                                m_row["created_at"] = get_current_time_utc()
                                matched_seller_rows.append(m_row)
                                ids_to_update.append(row["id"])
            else:
                if("is_detail_extracted" in d):
                    d.pop("is_detail_extracted", None)
                else:    
                    if d["items_sold_num"] >= 0:
                        matches = df_products[
                            (df_products["duplicate_of"] == d["id"]) &
                            (df_products["is_detail_extracted"] == 0) 
                        ]
                        if not matches.empty:
                            for _, row in matches.iterrows():
                                duplicate_row = d.copy()
                                duplicate_row["id"] = row["id"]
                                duplicate_row["page"] = row["page"]
                                duplicate_row["product_link"] = row["product_link"]
                                duplicate_row["source_row_id"] = d["id"]
                                duplicate_row["duplicate_of"] = row["duplicate_of"]
                                duplicate_row["created_at"] = get_current_time_utc()
                                duplicate_rows.append(duplicate_row)
                                ids_to_update.append(row["id"])
                         
        if matched_seller_rows:
            logger.info(f"found {len(matched_seller_rows)} same sellers so updating them as well")
            data.extend(matched_seller_rows)        

        if duplicate_rows:
            logger.info(f"found {len(duplicate_rows)} duplicate links so updating them as well")
            data.extend(duplicate_rows) 

        write_data_to_csv(data, output_file)
        mark_processed(df_products, ids_to_update)
        df_products.to_csv(input_file, index=False) 
        logger.info (f"{len(data)} records saved")
        data.clear()
        ids_to_update.clear()
        time.sleep(random.uniform(1, 2))


BATCH_SIZE = config.BATCH_SIZE
BOLD = "\033[1m"
RESET = "\033[0m"

instance_id = config.INSTANCE_ID
sellers = {}
log_dir = BASE_PATH + '/logs/sellers/' 
logger = custom_logger.setup_rotating_logger(log_path=log_dir, log_name=f"seller_scraper_{instance_id}.log")

stage = config.STAGE
user_data_dir = config.USER_DATA_DIR_PATH or None
driver_manager = None
hc_solver = None
phash_generator.compute_hashes_to_csv("hcaptcha/images/dogs", "hcaptcha/image_hashes_dogs.csv")
phash_generator.compute_hashes_to_csv("hcaptcha/images/pens", "hcaptcha/image_hashes_pens.csv")
phash_generator.compute_hashes_to_csv("hcaptcha/images/sparrow", "hcaptcha/image_hashes_sparrow.csv")
phash_generator.compute_hashes_to_csv("hcaptcha/images/fish_n_birds", "hcaptcha/image_hashes_fish_n_birds.csv")

df_dogs = pd.read_csv("hcaptcha/image_hashes_dogs.csv")
df_pens = pd.read_csv("hcaptcha/image_hashes_pens.csv")
df_sparrow = pd.read_csv("hcaptcha/image_hashes_sparrow.csv")
df_fish_n_birds = pd.read_csv("hcaptcha/image_hashes_fish_n_birds.csv")

try:
    driver_manager = ChromeDriverManager(logger, CHROMEDRIVER_PATH, headless=config.HEADLESS, user_data_dir=None, disable_imgs=False)
    if config.KILL_STALE_CHROME == True:
        driver_manager.kill_stale_chrome()   

    db = MySQL(logger=logger)

    categories_db = CategoryRepository(db, logger=logger)
    hc_solver = H_CAPTCHA_SOLVER(driver=None, logger=logger, df_dogs=df_dogs, df_pens=df_pens, df_sparrow=df_sparrow, df_fish_n_birds=df_fish_n_birds)

    while True:
        try:
            categories = categories_db.get_active_categories (instance_id, stage, config.SUBCATEGORY_RETRIES)
                    
            if len(categories) == 0:
                incomplete_categories = categories_db.get_incomplete_categories(instance_id, stage)
                if len(incomplete_categories) == 0:
                    logger.info(f"{BOLD}Seller scraped for all the subcatgories for the instance {instance_id}{RESET}")   
                    break;             
                else:
                    logger.info(f"{BOLD}Please check the following incomplete subcategories{RESET}")
                    for row  in incomplete_categories:
                        category = row['category_sanitized']
                        subcategory = row["subcategory_sanitized"]
                        logger.info(f"Category: {category} | subcategory: {subcategory} | status : {row['status']} | retries: {row['retries']}")
                    break;  
            

            for row in categories:
                try: 
                    results = []
                    ids_to_update = []
                    category = row['category_sanitized']
                    main_subcategory = row["main_subcategory_sanitized"]
                    subcategory = row["subcategory_sanitized"]
                    link = row["subcategory_link"]
                    file = subcategory + ".csv"

                    products_file = f"{BASE_PATH}{category}/{config.PRODUCTS_DIR}{"/" + main_subcategory if pd.notna(main_subcategory) and main_subcategory else ""}/{file}"
                    seller_path = f"{BASE_PATH}{category}/{config.SELLER_DIR}{"/" + main_subcategory if pd.notna(main_subcategory) and main_subcategory  else ""}/"

                    os.makedirs(seller_path, exist_ok=True)  
                    seller_file = seller_path + file

                    logger.info(f"{BOLD}Processing File: {subcategory} for main subcategory: {main_subcategory} & category: {category}{RESET}")

                    if os.path.exists(products_file):
                        df = pd.read_csv(products_file)
                       
                        sellers = load_filtered_sellers(seller_file, ITEMS_SOLD_THRESHOLD)

                        filtered = df[
                            (df["is_active"] == 1) &
                            (df["is_detail_extracted"] == 0)
                        ]
                        
                        if len(filtered) > 0:
                            categories_db.update_category(id=row["id"], status="IN_PROGRESS", retries=row["retries"] + 1,
                                                started_at=date_util.get_current_time_utc()
                                        )
                            
                            driver = driver_manager.launch()
                            hc_solver.driver = driver

                            extracted_sellers_ids = []

                            for index_inner, inner_row in filtered.iterrows():

                                if captcha_solved == True:
                                    phash_generator.compute_hashes_to_csv("hcaptcha/images/dogs", "hcaptcha/image_hashes_dogs.csv")
                                    phash_generator.compute_hashes_to_csv("hcaptcha/images/pens", "hcaptcha/image_hashes_pens.csv")
                                    phash_generator.compute_hashes_to_csv("hcaptcha/images/sparrow", "hcaptcha/image_hashes_sparrow.csv")
                                    phash_generator.compute_hashes_to_csv("hcaptcha/images/fish_n_birds", "hcaptcha/image_hashes_fish_n_birds.csv")

                                    df_dogs = pd.read_csv("hcaptcha/image_hashes_dogs.csv")
                                    df_pens = pd.read_csv("hcaptcha/image_hashes_pens.csv")
                                    df_sparrow = pd.read_csv("hcaptcha/image_hashes_sparrow.csv")
                                    df_fish_n_birds = pd.read_csv("hcaptcha/image_hashes_fish_n_birds.csv")

                                    hc_solver.df_dogs = df_dogs
                                    hc_solver.df_pens = df_pens
                                    hc_solver.df_sparrow = df_sparrow
                                    hc_solver.df_fish_n_birds = df_fish_n_birds
                                    captcha_solved = False
                                    time.sleep(1)

                                url = inner_row["product_link"]
                                id = inner_row["id"]
                                seller_id = inner_row["seller_id"]
                                seller_link =  inner_row["seller_link"]
                                extracted_from = inner_row["partial_detail_extraction_url"]
                                if (pd.notna(url) and 
                                    ((pd.isna(seller_id) | (seller_id == "")) or
                                    (seller_id and seller_id not in extracted_sellers_ids))
                                    ):
                                    logger.info (f"{BOLD}Processing id: {id} | Product URL: {url} of {subcategory} - {main_subcategory} - {category} {RESET}")
                                    logger.info (f"{BOLD}seller_id: {seller_id} | seller_link: {seller_link} | extracted_from: {extracted_from} {RESET}")
                                    try:
                                        info = extract_business_details(id, inner_row["page"], url, inner_row["product_name"],
                                                                        seller_id, seller_link, 
                                                                    extracted_from, inner_row["duplicate_of"])
                                    
                                        if info["is_detail_extracted"] == -1:   
                                            # info.pop("is_detail_extracted", None)
                                            #results.append(info)   
                                            info = extract_business_details(id, inner_row["page"], url, inner_row["product_name"], 
                                                                        "", "", 
                                                                    "", inner_row["duplicate_of"])
                                        if info["is_detail_extracted"] == -2: #captcha case
                                            info = extract_business_details(id, inner_row["page"], url, inner_row["product_name"], 
                                                                        seller_id, seller_link, 
                                                                    extracted_from, inner_row["duplicate_of"])     
                                            
                                        if info["is_detail_extracted"] == 1:
                                            info.pop("is_detail_extracted", None)
                                            results.append(info)
                                            ids_to_update.append(id)
                                            if info["seller_id"] and info["items_sold_num"] >= 0:
                                                extracted_sellers_ids.append(info["seller_id"])  
                                             
                                            
                                        if len(results) >= BATCH_SIZE:
                                            write_and_mark(results, seller_file, df, ids_to_update, products_file)
                                    except ( WebDriverException, TimeoutException, MaxRetryError) as e:
                                        logger.error(f"From ReadTimeout, WebException, Timeout  exception: {e.__class__.__name__} {str(e)}")
                                        driver_manager.close()    
                                        time.sleep(1)
                                        driver = driver_manager.launch()  
                                        time.sleep(1)
                                    except Exception as e:
                                         logger.error(f"{e.__class__.__name__} {str(e)}")
                                else:
                                    logger.info(f"Seller detials already extracted so skipped row with id: {inner_row["id"]} | seller_id: {inner_row["seller_id"]} | detail_extracted: {inner_row["is_detail_extracted"]}")

                            if results:
                                write_and_mark(results, seller_file, df, ids_to_update, products_file)

                        filtered = df[
                            (df["is_active"] == 1) &
                            (df["is_detail_extracted"] == 0)
                        ]   
                        if len(filtered) == 0: 
                            logger.info("No rows left with is_detail_extracted = 0")                
                           
                            categories_db.update_category(
                                id=row["id"],
                                status="COMPLETED",
                                completed_at=date_util.get_current_time_utc(),
                                total_records=len(df)
                            )
                            logger.info(f"{subcategory} of {category} is COMPLETED")
                        else:
                           
                            categories_db.update_category(
                                id=row["id"],
                                status="NEW"
                            )
                            logger.info(f"{subcategory} of {category} is set to NEW because some records are still not processed")
                    else:
                        logger.error(f" File not found: {products_file}")
                    
                except Exception as e:
                    logging.error(f"{e.__class__.__name__} {str(e)}")
                   
                    categories_db.update_category(
                        id=row["id"],
                        status="NEW"
                    )
                    logger.info(f"{subcategory} of {category} is set to NEW due to some exception")
                finally:
                    if results:
                        write_and_mark(results, seller_file, df, ids_to_update, products_file)   
                    driver_manager.close()     
        except Exception as e:
            logging.error(f"{e.__class__.__name__} {str(e)}")                
        finally:                
            db.close_connection()
except Exception as e:
    logging.error(f"{e.__class__.__name__} {str(e)}")                
finally:                
    driver_manager.close()          



