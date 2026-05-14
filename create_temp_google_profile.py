import tempfile
import shutil
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options

def create_temp_profile():
    temp_profile_dir = tempfile.mkdtemp()
    chrome_options = Options()
    chrome_options.add_argument(f"--user-data-dir={temp_profile_dir}")  # New profile
    chrome_options.add_argument("--no-first-run")  # Skip first run prompt
    chrome_options.add_argument("--no-default-browser-check")  # Skip default browser check
    chrome_options.add_argument("--disable-default-apps")  # No default apps

    # Optional: run without GPU / headless if needed
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    prefs = {
        "profile.managed_default_content_settings.images": 2,
        "profile.managed_default_content_settings.stylesheets": 2,
        "profile.managed_default_content_settings.fonts": 2,
    }
    chrome_options.add_experimental_option("prefs", prefs)
    chrome_options.add_argument('--blink-settings=imagesEnabled=false')

    # Often used together with other optimizations for automation
    chrome_options.add_argument('--disable-extensions')

    driver = webdriver.Chrome(options=chrome_options)
    user_agent = driver.execute_script("return navigator.userAgent;")
    print("Headless Mode User-Agent (Selenium):", user_agent)
    driver.get("https://www.google.com")
    print("Temporary profile created in:", temp_profile_dir)

    # When done, close browser and remove temporary profile folder
    driver.quit()
    #shutil.rmtree(temp_profile_dir)

if __name__ == "__main__":
    create_temp_profile()
