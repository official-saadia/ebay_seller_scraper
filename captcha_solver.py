import time
import requests
from selenium.webdriver.common.by import By
from selenium.webdriver.support.wait import WebDriverWait
import json
from urllib.parse import unquote, quote, quote_plus, urlsplit, urlparse, parse_qs
from selenium.webdriver.support import expected_conditions as EC
from PIL import Image
import imagehash
from io import BytesIO
from datetime import datetime
from pathlib import Path
from datetime import datetime, timedelta
from filelock import FileLock, Timeout

# Your 2Captcha API key
API_KEY = ""
# Target website's hCaptcha site key (found in the website's HTML)
SITE_KEY = ""
CAPTCHA_URL = "https://www.ebay.co.uk/splashui/captcha"
LOCK_PATH   = Path("hcaptcha/hcaptcha.lock")    # shared lock file
MARKER_PATH = Path("hcaptcha/hcaptcha_solved.txt")    # timestamp file
TIME_FORMAT = "%Y-%m-%d %H:%M:%S"          # local time format
LOCK_TIMEOUT = 30   

class H_CAPTCHA_SOLVER:

    def __init__(self, driver=None, logger=None, df_dogs=None, df_pens=None, df_sparrow=None, df_fish_n_birds=None):
        self.driver = driver
        self.logger = logger
        self.df_dogs = df_dogs
        self.df_pens = df_pens
        self.df_sparrow = df_sparrow
        self.df_fish_n_birds = df_fish_n_birds

    def solve_hcaptcha(self, curren_url):
        captcha_iframe = None
        captcha_salt = None
        retry = 0
        try:
            with FileLock(str(LOCK_PATH), timeout=LOCK_TIMEOUT):
                if not self.is_older_than(15):
                    seller_url = self.extract_ru_param(curren_url)
                    self.driver.get(seller_url)
                    time.sleep(2)
                    if not self.driver.current_url.startswith(CAPTCHA_URL):
                        self.logger.info(f"Already processed recently at {self.read_local_time()}")
                        return "already-solved"
                try:
                    time.sleep(3)
                    captcha = WebDriverWait(self.driver, 15).until(
                        EC.presence_of_element_located((By.CLASS_NAME, 'target-icaptcha-slot'))
                    )
                    
                    captcha_iframe = captcha.find_elements(By.TAG_NAME, 'iframe')[0]
                    captcha_salt = captcha_iframe.get_attribute('data-hcaptcha-widget-id')
                except:
                    pass 
                
                if captcha_salt is None:
                    self.logger.info("salt is none")
                    recaptcha = WebDriverWait(self.driver, 5).until(
                        EC.presence_of_element_located((By.CLASS_NAME, 'recaptcha-checkbox-border'))
                    )
                    if recaptcha:
                        recaptcha.click()
                        self.logger.info("Recaptcha Clicked")
                        time.sleep(1)
                        return "recaptcha solved"
                    return "recaptcha failed"
                else :
                    try:
                        self.driver.switch_to.frame(captcha_iframe)
                        h = self.driver.find_element(By.ID, "checkbox")
                        
                        if h:
                            self.logger.info("Checkbox found")
                            h.click()
                            time.sleep(10)
                            self.driver.switch_to.parent_frame() 
                            time.sleep(2)
                            captcha_challenge = self.driver.find_element(By.XPATH, "//iframe[@title='Main content of the hCaptcha challenge']")
                            self.driver.switch_to.frame(captcha_challenge)
                            time.sleep(2)
                            submit = self.driver.find_element(By.CSS_SELECTOR, ".button-submit")
                            if submit:
                                while(retry < 3):
                                    captcha_imgs = []
                                    # challenge = self.driver.find_element(By.CSS_SELECTOR, ".challenge")
                                    challenge = WebDriverWait(self.driver, 15).until(
                                        EC.presence_of_element_located((By.CSS_SELECTOR, '.challenge'))
                                    )
                                    # challenge_example = None
                                    # try:
                                    #     challenge_example = challenge.find_element(By.CSS_SELECTOR, ".challenge-example .image").get_attribute("style").split("url(\"")[1].split("\")")[0] 
                                    # except:
                                    #     pass    

                                    if challenge:
                                        tasks = challenge.find_elements(By.CSS_SELECTOR, ".task-grid .task")
                                        challenge_text = challenge.find_element(By.CSS_SELECTOR, ".prompt-text").text
                                        self.logger.info(f"Challenge: {challenge_text}")
                                        i = 1
                                        for task in tasks:
                                            task_id = task.get_attribute("aria-label")
                                            image_url = task.find_element(By.CSS_SELECTOR, ".image").get_attribute("style").split("url(\"")[1].split("\")")[0]
                                            # self.logger.info(image_url)
                                            captcha_imgs.append(image_url)

                                            session = requests.Session()
                                            cookies = self.driver.get_cookies()
                                            for cookie in cookies:
                                                session.cookies.set(cookie['name'], cookie['value'])
                                                
                                            response = session.get(image_url)
                                            response.raise_for_status()
                                            captcha_image_bytes = response.content

                                            with Image.open(BytesIO(captcha_image_bytes)) as img:
                                                if img.mode != 'RGB':
                                                    img = img.convert("RGB")
                                                captcha_image_hash = imagehash.phash(img)
                                            self.logger.info(f"task id: {task_id} | phash:{captcha_image_hash}")
                                            i = i+1
                                            
                                            # Find exact matches
                                            match_found = False
                                            if challenge_text == "Click all items that weigh less than what is shown in the example":
                                                match_found = self.match_image(self.df_pens, "pens", captcha_image_hash, 10, captcha_image_bytes)
                                                    
                                            elif challenge_text == "Find all creatures that walk on four legs":
                                                match_found = self.match_image(self.df_dogs, "dogs", captcha_image_hash, 12, captcha_image_bytes)
                                            elif challenge_text == "Pick all creatures that could shelter in the item shown in the example":    
                                                 match_found = self.match_image(self.df_sparrow, "sparrow", captcha_image_hash, 12, captcha_image_bytes)
                                            elif challenge_text == "Select everything physically SMALLER than the item in the image": 
                                                match_found = self.match_image(self.df_fish_n_birds, "fish_n_birds", captcha_image_hash, 11, captcha_image_bytes)    
                                            else:
                                                self.logger.error(f"Captcha challenge text not handled: {challenge_text}")        
                                            
                                            if match_found:
                                                task.click()
                                                self.logger.info(f"task id matched: {task_id}")
                                                
                                        time.sleep(1)
                                        self.driver.save_screenshot(f"hcaptcha/screenshots/{datetime.now()}.png")
                                        time.sleep(1)
                                        #self.driver.find_element(By.CSS_SELECTOR, ".refresh-off").click()
                                        submit.click() 
                                        time.sleep(5)
                                        if self.driver.current_url.startswith(CAPTCHA_URL):
                                            self.logger.info(f"Couldn't solve captcha in {retry} attempt. So retyring")
                                            retry = retry + 1
                                        else:
                                            self.driver.switch_to.parent_frame()
                                            self.logger.info("Captcha Solved")
                                            self.write_local_time()
                                            return "solved"
                                        

                                if retry >= 3:
                                    self.driver.switch_to.parent_frame()
                                    return None
                    except Exception as e:
                        self.logger.info("Error:" + str(e)) 
                        self.driver.save_screenshot(f"hcaptcha/screenshots/{datetime.now()}.png")
                        return None  
        except Timeout:
            # Could not acquire the lock within LOCK_TIMEOUT seconds
            self.logger.info(f"Another process is still working; "
                f"could not acquire lock within {LOCK_TIMEOUT} seconds.")  
            ## Try 2captcha to solve the captcha
            # # Step 1: Submit hCaptcha task to 2Captcha
            # captcha_url = "https://2captcha.com/in.php"
            # data = {
            #     "key": API_KEY,
            #     "method": "hcaptcha",
            #     "sitekey": SITE_KEY,
            #     "pageurl": curren_url,
            #     "json": 1  # Return response in JSON
            # }

            # # Send request to 2Captcha
            # response = requests.post(captcha_url, data=data).json()
            
            # if response["status"] != 1:
            #     self.logger.error(f"Failed to submit captcha Unknown error {response.get("request", "Unknown error")}")
            #     return None

            # captcha_id = response["request"]
            # self.logger.info(f"Captcha task submitted. Waiting for solution for captcha_id {captcha_id}")

            # # Step 2: Poll for the solution
            # retrieve_url = f"https://2captcha.com/res.php?key={API_KEY}&action=get&id={captcha_id}&json=1"
            
            # for _ in range(20):  # Try for ~100 seconds (5s delay * 20 attempts)
            #     time.sleep(5)  # Wait 5 seconds before checking
            #     result = requests.get(retrieve_url).json()
                
            #     if result["status"] == 1:
            #         self.logger.info("Captcha solved successfully!")
            #         hcaptcha_token = result["request"]  
            #         if hcaptcha_token:
            #             self.logger.info(f"hCaptcha Token {hcaptcha_token}")
            #             self.logger.info(f"Waiting for target-icaptcha-slot to load")
            #             #WebDriverWait(self.driver, 7).until(EC.presence_of_element_located((By.CLASS_NAME, 'target-icaptcha-slot')))
            #             self.logger.info(f"Loaded")
                        
            #             # captcha_src = captcha_iframe.get_attribute('src')
            #             self.logger.info(f"Captcha salt is : {captcha_salt}")
            #             captcha_data = None
            #             for inpt in self.driver.find_element(By.ID, 'CentralArea').find_elements(By.TAG_NAME, 'input'):
            #                 if 'captcha-data' in inpt.get_attribute('id'):
            #                     captcha_data = inpt.get_attribute('value')
            #                     break
            #             captcha_data = json.loads(captcha_data)
            #             captcha_data['pvt'] = 1672415153990
            #             captcha_data['cvt'] = 1672415154397
            #             captcha_data['crt'] = 1672415221788

                    
            #             captcha_data['token'] = hcaptcha_token
            #             captcha_data_quoted = quote(json.dumps(captcha_data))

            #             self.logger.info(f"Insert token and submit captcha")
                        
            #             self.driver.execute_script(f"""
            #             document.getElementsByName("g-recaptcha-response")[0].innerHTML = "{hcaptcha_token}";
            #             document.getElementsByName("h-captcha-response")[0].innerHTML = "{hcaptcha_token}";
            #             document.getElementById("h-captcha-response-{captcha_salt}").innerHTML = "{hcaptcha_token}";

            #             let scr = document.createElement('input');
            #             scr.name = 'captchaTokenInput';
            #             scr.type = 'hidden';
            #             scr.value = "{captcha_data_quoted}";
            #             document.getElementById('captcha_form').appendChild(scr);

            #             let iframes = document.getElementsByTagName("iframe");
            #             iframes[1].setAttribute("data-hcaptcha-response", "{hcaptcha_token}");
            #             document.getElementById('captcha_form').submit();
            #             captchaCallback(true);
            #             """)
            #             self.logger.info(f"hCaptcha solved")
            #             return "solved"
                            
            #         else:
            #             self.logger.error("Failed to get hCaptcha token.")

            #     elif result["request"] != "CAPCHA_NOT_READY":
            #         self.logger.error(f"Failed to solve captcha Unknown error")
            #         return None

            # self.logger.error("Timeout: Captcha not solved in time.")
            # return None
          
    def match_image(self, df, type, captcha_image_hash, threshold, captcha_image_bytes):
        min_distance = -1
        closest_match = -1
        for saved_str in df["phash"]:
            saved_hash = imagehash.hex_to_hash(saved_str)
            distance = saved_hash - captcha_image_hash
            if distance <= threshold:
                #self.logger.info(f"Match found! Hamming distance: {distance}")
                if min_distance == -1:
                    min_distance = distance
                elif min_distance > distance:
                    min_distance = distance   
            else:
                if closest_match == -1:
                    closest_match = distance
                elif closest_match > distance:
                    closest_match = distance    
        if (min_distance > 0 and min_distance <= threshold):
            with open(f"hcaptcha/images/{type}/{captcha_image_hash}.jpg", "wb") as f:
                    f.write(captcha_image_bytes)
                    time.sleep(0.2)
                  
        if min_distance > -1:
            self.logger.info(f"Match found! Min hamming distance: {min_distance}")
            return True  
        else: 
            if closest_match >= threshold and  closest_match <= (threshold + 25):
                self.logger.info(f"Closest mactch {closest_match} | Min distance: {min_distance}")
                with open(f"hcaptcha/images/un_categorized/{captcha_image_hash}.jpg", "wb") as f:
                    f.write(captcha_image_bytes)
                    time.sleep(0.2)           
        return False     

    def write_local_time(self, path: Path = MARKER_PATH) -> None:
        """Write current local time to file."""
        now = datetime.now() - timedelta(seconds=5)   # subtract 10 seconds
        path.write_text(now.strftime(TIME_FORMAT))

    def read_local_time(self, path: Path = MARKER_PATH) -> datetime | None:
        """Read local time from file, or None if file missing/invalid."""
        if not path.exists():
            return None
        try:
            return datetime.strptime(path.read_text().strip(), TIME_FORMAT)
        except ValueError:
            return None

    def is_older_than(self, minutes: int, path: Path = MARKER_PATH) -> bool:
        """True if saved time is more than `minutes` old or file missing."""
        saved = self.read_local_time(path)
        if saved is None:
            return True
        return datetime.now() - saved > timedelta(minutes=minutes)    
    
    def extract_ru_param(self, url: str) -> str:
        """
        Extracts and decodes the 'ru' query parameter from a given URL.
        
        :param url: The full URL containing the 'ru' parameter.
        :return: Decoded URL string or an empty string if 'ru' not found.
        """
        parsed_url = urlparse(url)
        query_params = parse_qs(parsed_url.query)
        ru_encoded = query_params.get("ru", [""])[0]
        return unquote(ru_encoded.strip())
