import time
import requests

from urllib.parse import urlparse, parse_qs
from bs4 import BeautifulSoup
from datetime import datetime, timezone, timedelta
from selenium.webdriver.common.by import By
from selenium.common.exceptions import TimeoutException, WebDriverException, SessionNotCreatedException
from urllib3.exceptions import MaxRetryError


CHALLENGE_URL = "ebay.co.uk/splashui/challenge"

_EMPTY_DETAILS = {
    "seller_id":                        "",
    "seller_link":                      "",
    "seller_link_complete":             "",
    "partial_detail_extraction_status": "NEW",
    "partial_detail_extraction_url":    "",
}

_REQUEST_HEADERS = {
    "User-Agent":                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                 "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36",
    "Accept":                    "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language":           "en-US,en;q=0.5",
    "Accept-Encoding":           "gzip, deflate",
    "DNT":                       "1",
    "Connection":                "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}


class SellerDetailExtractor:

    def __init__(self, logger, driver_manager):
        self.logger         = logger
        self.driver_manager = driver_manager
        self.driver         = None
        self.last_poll_time = None   # was a module-level global — moved here

    # ------------------------------------------------------------------ #
    #  Public API                                                          #
    # ------------------------------------------------------------------ #
    def extract_seller_details(self, id, url, interval, redirection_wait):
        """
        Try to extract seller_id and seller_link from a product page.
        Tries the requests API first; falls back to Selenium if blocked.
        Returns a details dict — never raises.
        """
        self.logger.info(f"Processing id: {id} | url: {url}")

        details          = dict(_EMPTY_DETAILS)
        html             = None
        extracted_from   = None
        extraction_method = "Both"

        try:
            html, extracted_from, extraction_method = self._fetch_html(
                url, interval, redirection_wait
            )

            if html:
                seller_id, seller_url = self._parse_seller_info(html)

                if seller_url:
                    details["seller_link_complete"] = seller_url
                    details["seller_link"]          = seller_url.split("?", 1)[0]

                if seller_id:
                    details["seller_id"]                        = seller_id
                    details["partial_detail_extraction_status"] = "COMPLETED"
                else:
                    details["partial_detail_extraction_status"] = "FAILED"

            details["partial_detail_extraction_url"] = extracted_from

        except (requests.exceptions.ReadTimeout,
                WebDriverException,
                TimeoutException,
                MaxRetryError) as e:
            self.logger.error(
                f"Network/driver error in extract_seller_details: "
                f"{e.__class__.__name__} {e}"
            )
            self.driver = self.driver_manager.close()

        except SessionNotCreatedException as e:
            self.logger.error(
                f"SessionNotCreatedException: {e.__class__.__name__} {e} | "
                f"user_data_dir: {self.driver_manager.user_data_dir}"
            )

        except Exception as e:
            self.logger.error(
                f"Unexpected error in extract_seller_details: "
                f"{e.__class__.__name__} {e}"
            )

        finally:
            # Log only — no return here (returning inside finally suppresses exceptions)
            self.logger.info(
                f"Extracted via [{extraction_method}]: {details}\n"
            )

        return details   # ← outside finally so exceptions propagate correctly

    # ------------------------------------------------------------------ #
    #  HTML fetching                                                       #
    # ------------------------------------------------------------------ #
    def _fetch_html(self, url, interval, redirection_wait):
        """
        Returns (html, extracted_from_url, extraction_method).
        Tries requests first; falls back to Selenium.
        """
        html              = None
        extracted_from    = None
        extraction_method = "Both"

        #  API attempt #
        if self._api_poll_allowed(interval):
            response = self._get_final_url(url)

            if response is not None:
                self.logger.info(
                    f"API response: {response.url} | status: {response.status_code}"
                )

                if CHALLENGE_URL in response.url:
                    self.last_poll_time = datetime.now()

                elif response.url == url and response.status_code == 200:
                    html              = response.text
                    extracted_from    = response.url
                    extraction_method = "API"
                    # Close Selenium if it was open — API succeeded
                    if self.driver is not None:
                        self.driver = self.driver_manager.close()

                elif response.status_code == 400:
                    self.last_poll_time = datetime.now()

        #  Selenium fallback  #
        if html is None:
            html, extracted_from, extraction_method = self._fetch_with_selenium(
                url, redirection_wait
            )

        return html, extracted_from, extraction_method

    def _api_poll_allowed(self, interval):
        """Return True if enough time has passed since the last API poll."""
        if self.last_poll_time is None:
            return True
        elapsed = datetime.now() - self.last_poll_time
        return elapsed >= timedelta(minutes=interval)

    def _get_final_url(self, url):
        """
        Fetch url via requests, following up to 2 hops.
        Handles eBay's challenge redirect by extracting the real URL from 'ru' param.
        Returns a Response or None on error.
        """
        session = requests.Session()
        session.headers.update(_REQUEST_HEADERS)
        session.max_redirects = 3

        try:
            for _ in range(2):
                response = session.get(url, allow_redirects=True, timeout=10)

                if CHALLENGE_URL not in response.url:
                    break

                # Extract real URL from eBay challenge redirect
                parsed      = urlparse(response.url)
                query_params = parse_qs(parsed.query)
                if "ru" not in query_params:
                    break

                real_url = query_params["ru"][0]
                response = session.get(real_url, allow_redirects=True, timeout=10)
                if response.url == url:
                    self.logger.info(f"Resolved after challenge redirect: {response.url}")
                    break

            return response

        except requests.exceptions.TooManyRedirects:
            self.logger.error("Too many redirects — eBay may be blocking this request.")
            return None
        except Exception as e:
            self.logger.error(f"Request error: {e}")
            return None
        finally:
            session.close()

    def _fetch_with_selenium(self, url, redirection_wait):
        """
        Load url in Chrome, wait for challenge redirect to resolve.
        Returns (html, extracted_from, extraction_method).
        """
        self.logger.info("Falling back to Selenium")

        if self.driver is None:
            self.driver = self.driver_manager.launch()

        self.driver.get(url)

        # Poll until challenge clears or timeout
        wait_step = 0.5
        elapsed   = 0.0
        while elapsed < redirection_wait:
            if CHALLENGE_URL not in self.driver.current_url:
                break
            self.logger.info(
                f"Challenge active — waiting {wait_step}s "
                f"({elapsed:.1f}/{redirection_wait}s elapsed)"
            )
            time.sleep(wait_step)
            elapsed += wait_step

        current = self.driver.current_url

        if current == url:
            self.logger.info(f"Selenium URL matched: {current}")
            return self.driver.page_source, current, "SELENIUM"

        if CHALLENGE_URL in current:
            self.logger.warning(f"Still on challenge page after {redirection_wait}s")
            return None, None, "SELENIUM"

        # Redirected to a different page (not challenge, not original URL)
        self.logger.warning(f"URL mismatch — expected: {url} | got: {current}")
        return None, None, "SELENIUM"

    # ------------------------------------------------------------------ #
    #  HTML parsing                                                        #
    # ------------------------------------------------------------------ #
    def _parse_seller_info(self, html):
        """
        Parse seller_id and seller_url from product page HTML.
        Returns (seller_id, seller_url) — either may be None.
        """
        soup        = BeautifulSoup(html, "html.parser")
        seller_id   = None
        seller_url  = None

        seller_info = soup.find("div", class_="x-sellercard-atf__info")
        if not seller_info:
            return None, None

        about_div = seller_info.find("div", class_="x-sellercard-atf__info__about-seller")
        if not about_div:
            return None, None

        # ── Seller URL #
        seller_a = seller_info.find("a", class_="ux-action")
        if seller_a and seller_a.get("href"):
            seller_url = seller_a["href"].split("?", 1)[0]
        elif ':"Seller information","URL":"' in html:
            seller_url = (
                html.split(':"Seller information","URL":"', 1)[1]
                    .split('"}'  , 1)[0]
            )

        # ── Seller ID #
        name_span = about_div.find("span", class_="ux-textspans")
        if name_span:
            seller_id = self._clean_seller_id(name_span.text)
        else:
            # Fallback: look in data-item div
            data_div = seller_info.find("div", class_="x-sellercard-atf__data-item")
            if data_div:
                name_span = data_div.find("span", class_="ux-textspans")
                if name_span:
                    seller_id = self._clean_seller_id(name_span.text)

        return seller_id, seller_url

    @staticmethod
    def _clean_seller_id(raw):
        """Normalize raw seller name text to a clean lowercase id."""
        return raw.replace(" ", "").split("(", 1)[0].lower()