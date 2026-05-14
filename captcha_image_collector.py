import os
import time
import shutil
import requests
import pandas as pd
import imagehash

from io import BytesIO
from PIL import Image
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium_stealth import stealth

import phash_generator


# ── Constants ─────────────────────────────────────────────────────────────── #

CAPTCHA_URL = (
    "https://www.ebay.co.uk/splashui/captcha?ap=1&appName=orch"
    "&ru=https%3A%2F%2Fwww.ebay.co.uk%2Fstr%2Fmeekoprints"
    "&iid=eda0dbbb-2dd5-4d92-ac8a-ce9f0c98a33c"
    "&iim=HMzkuNz&iia=rETguMjrM&iiz=HzeIxLjQ2aKG"
)

# Maps each captcha challenge prompt to:
# (dataframe key, image save folder name, hamming distance threshold)
CHALLENGE_CONFIG = {
    "Click all items that weigh less than what is shown in the example":      ("pens",         "pens",         10),
    "Find all creatures that walk on four legs":                              ("dogs",         "dogs",         11),
    "Pick all creatures that could shelter in the item shown in the example": ("sparrow",      "sparrow",      12),
    "Select everything physically SMALLER than the item in the image":        ("fish_n_birds", "fish_n_birds", 11),
}


# ── Hash CSV helpers ───────────────────────────────────────────────────────── #

def build_hash_csvs():
    """
    Pre-compute pHash values for all known captcha image categories
    and save them to CSV files.

    Must be run before starting the captcha solver so the hash
    lookup tables are ready.
    """
    phash_generator.compute_hashes_to_csv(
        "ebay_scraper/hcaptcha/images/dogs",
        "ebay_scraper/hcaptcha/image_hashes_dogs.csv",
    )
    phash_generator.compute_hashes_to_csv(
        "ebay_scraper/hcaptcha/images/pens",
        "ebay_scraper/hcaptcha/image_hashes_pens.csv",
    )
    phash_generator.compute_hashes_to_csv(
        "hcaptcha/images/sparrow",
        "hcaptcha/image_hashes_sparrow.csv",
    )
    phash_generator.compute_hashes_to_csv(
        "hcaptcha/images/fish_n_birds",
        "hcaptcha/image_hashes_fish_n_birds.csv",
    )


def load_hash_dataframes():
    """
    Load the pre-computed pHash CSV files into memory as a dictionary
    of DataFrames, one per image category.

    Returns:
        A dict mapping category name → pandas DataFrame with columns
        ['file_name', 'phash'].
    """
    return {
        "dogs":         pd.read_csv("ebay_scraper/hcaptcha/image_hashes_dogs.csv"),
        "pens":         pd.read_csv("ebay_scraper/hcaptcha/image_hashes_pens.csv"),
        "sparrow":      pd.read_csv("hcaptcha/image_hashes_sparrow.csv"),
        "fish_n_birds": pd.read_csv("hcaptcha/image_hashes_fish_n_birds.csv"),
    }


# ── Image matching ─────────────────────────────────────────────────────────── #

def match_image(df, image_type, captcha_image_hash, threshold, captcha_image_bytes):
    """
    Check if a captcha image matches any known image in the hash table.

    Compares the incoming image's pHash against every stored hash using
    Hamming distance. A distance <= threshold means it's a match.

    Side effects:
      - Saves the image to the category folder if it's a near-match
        (distance > 0) so the dataset grows over time.
      - Saves borderline images (distance just above threshold) to
        'un_categorized' for manual review.

    Args:
        df:                  DataFrame of known hashes for this category.
        image_type:          Category label used in the save path.
        captcha_image_hash:  pHash of the incoming captcha image.
        threshold:           Maximum Hamming distance to count as a match.
        captcha_image_bytes: Raw image bytes (used to save new samples).

    Returns:
        True if a matching hash was found within the threshold, False otherwise.
    """
    min_distance     = None
    closest_no_match = None

    for saved_str in df["phash"]:
        saved_hash = imagehash.hex_to_hash(saved_str)
        distance   = saved_hash - captcha_image_hash

        if distance <= threshold:
            if min_distance is None or distance < min_distance:
                min_distance = distance
        else:
            if closest_no_match is None or distance < closest_no_match:
                closest_no_match = distance

    # Save near-duplicates to grow the training dataset
    if min_distance is not None and min_distance > 0:
        _save_image(
            captcha_image_bytes,
            f"hcaptcha/images/{image_type}/{captcha_image_hash}.jpg",
        )

    if min_distance is not None:
        print(f"Match found! Min hamming distance: {min_distance}")
        return True

    # Save borderline images for manual review
    if (
        closest_no_match is not None
        and threshold <= closest_no_match <= threshold + 10
    ):
        _save_image(
            captcha_image_bytes,
            f"hcaptcha/images/un_categorized/{captcha_image_hash}.jpg",
        )

    return False


def _save_image(image_bytes, path):
    """
    Write raw image bytes to disk at the given path.
    Creates any missing parent directories automatically.

    Args:
        image_bytes: Raw bytes of the image to save.
        path:        Full file path including filename and extension.
    """
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(image_bytes)


# ── Browser setup ──────────────────────────────────────────────────────────── #

def create_driver():
    """
    Create and return a Selenium Chrome WebDriver configured for
    captcha interaction (not headless, images enabled).

    Looks for chromedriver via the CHROMEDRIVER_PATH environment variable
    or falls back to searching the system PATH.

    Returns:
        A configured Selenium WebDriver instance.

    Raises:
        EnvironmentError: If chromedriver cannot be found.
    """
    chromedriver_path = (
        os.environ.get("CHROMEDRIVER_PATH") or shutil.which("chromedriver")
    )
    if not chromedriver_path:
        raise EnvironmentError(
            "ChromeDriver not found. Set CHROMEDRIVER_PATH env var "
            "or ensure chromedriver is on your PATH."
        )

    options = Options()
    options.page_load_strategy = "eager"
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--no-sandbox")
    options.add_argument("--start-maximized")
    options.add_argument(
        "--user-agent=Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
    )
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("disable-infobars")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(
        service=Service(executable_path=chromedriver_path), options=options
    )
    stealth(
        driver,
        languages=["en-US", "en"],
        vendor="Google Inc.",
        platform="Win32",
        webgl_vendor="Intel Inc.",
        renderer="Intel Iris OpenGL Engine",
        fix_hairline=True,
    )
    return driver


def build_session(driver):
    """
    Create a requests.Session that carries the current browser's cookies.

    This allows downloading captcha images using the same authenticated
    session as the browser, avoiding permission errors.

    Args:
        driver: Active Selenium WebDriver instance.

    Returns:
        A requests.Session with browser cookies loaded.
    """
    session = requests.Session()
    for cookie in driver.get_cookies():
        session.cookies.set(cookie["name"], cookie["value"])
    return session


# ── Captcha solving ────────────────────────────────────────────────────────── #

def process_challenge_grid(driver, dfs):
    """
    Process one 3x3 captcha challenge grid.

    Reads the challenge prompt, downloads each of the 9 images,
    computes their pHash, and clicks any images that match the
    known hash table for the relevant category.

    Args:
        driver: Active Selenium WebDriver focused on the captcha iframe.
        dfs:    Dict of category → DataFrame of known pHashes.

    Returns:
        True if the grid was processed, False if the challenge text is unknown.
    """
    wait = WebDriverWait(driver, 10)

    challenge      = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".challenge")))
    challenge_text = challenge.find_element(By.CSS_SELECTOR, ".prompt-text").text.strip()

    print(f"Challenge: {challenge_text}")

    config = CHALLENGE_CONFIG.get(challenge_text)
    if not config:
        print(f"Unhandled challenge text: {challenge_text}")
        return False

    df_key, image_type, threshold = config
    df      = dfs[df_key]
    session = build_session(driver)  # one session for all 9 images

    tasks = challenge.find_elements(By.CSS_SELECTOR, ".task-grid .task")
    for idx, task in enumerate(tasks, start=1):
        image_url = (
            task.find_element(By.CSS_SELECTOR, ".image")
                .get_attribute("style")
                .split('url("')[1]
                .split('")')[0]
        )

        response    = session.get(image_url)
        response.raise_for_status()
        image_bytes = response.content

        with Image.open(BytesIO(image_bytes)) as img:
            img      = img.convert("RGB")
            new_hash = imagehash.phash(img)

        print(f"  [{idx}/{len(tasks)}] hash: {new_hash}")

        if match_image(df, image_type, new_hash, threshold, image_bytes):
            task.click()

    return True


def solve_captcha(driver, dfs):
    """
    Complete the full hCaptcha flow: click the checkbox, wait for the
    challenge to appear, then keep solving grids until the captcha is cleared.

    Steps:
      1. Click the captcha checkbox
      2. Switch into the challenge iframe
      3. Loop: process each 3x3 grid, then click refresh for the next one

    Args:
        driver: Active Selenium WebDriver on the captcha page.
        dfs:    Dict of category → DataFrame of known pHashes.
    """
    wait = WebDriverWait(driver, 15)

    # Switch into the checkbox iframe and click it
    captcha_slot   = wait.until(EC.presence_of_element_located((By.CLASS_NAME, "target-icaptcha-slot")))
    captcha_iframe = captcha_slot.find_elements(By.TAG_NAME, "iframe")[0]
    driver.switch_to.frame(captcha_iframe)

    checkbox = wait.until(EC.presence_of_element_located((By.ID, "checkbox")))
    checkbox.click()
    print("Checkbox clicked")

    driver.switch_to.parent_frame()

    # Wait for the challenge grid iframe to appear
    challenge_iframe = wait.until(
        EC.presence_of_element_located(
            (By.XPATH, "//iframe[@title='Main content of the hCaptcha challenge']")
        )
    )
    driver.switch_to.frame(challenge_iframe)
    wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".button-submit")))

    while True:
        process_challenge_grid(driver, dfs)

        print("Refreshing challenge...")
        time.sleep(2)

        try:
            driver.find_element(By.CSS_SELECTOR, ".refresh-off").click()
        except Exception as e:
            print(f"Could not click refresh: {e}")
            break

        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, ".task-grid .task"))
        )


# ── Entry point ────────────────────────────────────────────────────────────── #

def main():
    """
    Entry point for the captcha image collector.

    Builds hash CSVs, loads them, then opens the captcha page
    and solves it using the custom hash-based solver.
    """
    build_hash_csvs()
    dfs    = load_hash_dataframes()
    driver = create_driver()

    try:
        driver.get(CAPTCHA_URL)
        solve_captcha(driver, dfs)
    except Exception as e:
        print(f"Error: {e}")
    finally:
        driver.quit()
        print("Browser closed.")


if __name__ == "__main__":
    main()
