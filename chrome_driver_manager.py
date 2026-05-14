import os
import time
import glob
import shutil
import psutil

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import WebDriverException
from selenium_stealth import stealth
from urllib.parse import urlparse

import undetected_chromedriver as uc


class ChromeDriverManager:
    """
    Manages the lifecycle of a Selenium Chrome WebDriver instance.

    Handles launching, health-checking, cleanup of stale processes,
    and optional proxy support via undetected-chromedriver.
    """

    def __init__(self, logger, chromedriver_path, headless=True,
                 user_data_dir=None, disable_imgs=True):
        """
        Set up the manager with driver configuration.

        Args:
            logger:            Logger instance for status and error messages.
            chromedriver_path: Full path to the chromedriver binary.
            headless:          Run Chrome without a visible window (default True).
            user_data_dir:     Optional Chrome profile directory path.
            disable_imgs:      Disable images, stylesheets, and fonts for faster loading (default True).
        """
        self.logger           = logger
        self.chromedriver_path = chromedriver_path
        self.headless         = headless
        self.user_data_dir    = user_data_dir
        self.disable_imgs     = disable_imgs
        self.driver           = None

    def launch(self):
        """
        Start a new Chrome WebDriver with anti-detection settings applied.

        Applies selenium-stealth to disguise the browser as a regular user session.
        Images, stylesheets, and fonts are disabled if disable_imgs is True.

        Returns:
            The active Selenium WebDriver instance.
        """
        self.logger.info("Launching Web Driver")

        options = Options()
        options.page_load_strategy = "eager"

        if self.disable_imgs:
            prefs = {
                "profile.managed_default_content_settings.images": 2,
                "profile.managed_default_content_settings.stylesheets": 2,
                "profile.managed_default_content_settings.fonts": 2,
            }
            options.add_experimental_option("prefs", prefs)
            options.add_argument("--blink-settings=imagesEnabled=false")
            options.add_argument("--disable-extensions")

        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--no-sandbox")
        options.add_argument("--start-maximized")
        options.add_argument(
            "--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/148.0.7778.167 Safari/537.36"
        )
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("disable-infobars")
        options.add_argument("--disable-gpu")

        if self.user_data_dir:
            options.add_argument(f"--user-data-dir={self.user_data_dir}")
            options.add_argument("--profile-directory=Default")

        if self.headless:
            options.add_argument("--headless=new")

        self.driver = webdriver.Chrome(
            service=Service(self.chromedriver_path), options=options
        )

        stealth(
            self.driver,
            languages=["en-US", "en"],
            vendor="Google Inc.",
            platform="Linux x86_64",
            webgl_vendor="Google Inc.",
            renderer="Google SwiftShader",
            fix_hairline=True,
        )

        self.logger.info("Web Driver launched")
        return self.driver

    def ensure_alive(self):
        """
        Check if the current driver session is still active.
        If the driver is missing or unresponsive, relaunch it.

        Returns:
            A healthy WebDriver instance.
        """
        if self.driver is None or self.driver.session_id is None:
            self.logger.warning("Driver session is None, relaunching...")
            return self.launch()

        try:
            _ = self.driver.current_url
        except WebDriverException:
            self.logger.warning("Driver seems dead, relaunching...")
            return self.launch()

        return self.driver

    def close(self):
        """
        Quit the Chrome browser and reset the driver reference to None.

        Safe to call even if the driver was never launched.
        """
        if self.driver:
            self.driver.quit()
            self.driver = None
            self.logger.info("Closed Web Driver")
        else:
            self.logger.info("Driver is not launched/already closed")

    def kill_driver(self):
        """
        Forcefully shut down the Chrome browser and all related processes.

        Steps:
          1. Try a graceful driver.quit()
          2. Kill the chromedriver process and its Chrome children by PID
          3. Kill any orphaned Chrome processes using the user_data_dir
          4. Delete the user_data_dir folder if it exists
          5. Clean up stale Chrome temp directories in /tmp
        """
        try:
            self.logger.info("Attempting graceful shutdown with driver.quit()...")
            self.driver.quit()
            time.sleep(1)
        except Exception as e:
            self.logger.error(f"driver.quit() failed: {e}")

        try:
            driver_pid = self.driver.service.process.pid
            if psutil.pid_exists(driver_pid):
                parent = psutil.Process(driver_pid)
                self.logger.info(f"Killing chromedriver (PID {driver_pid})...")

                for child in parent.children(recursive=True):
                    if psutil.pid_exists(child.pid):
                        self.logger.info(f"Killing Chrome child (PID {child.pid})...")
                        child.kill()

                parent.kill()
                self.logger.info("Chromedriver killed.")
            else:
                self.logger.info("Chromedriver already exited.")
        except Exception as e:
            self.logger.error(f"Error cleaning up processes: {e}")

        if self.user_data_dir:
            # Kill any Chrome processes still using this profile directory
            for proc in psutil.process_iter(["pid", "cmdline"]):
                try:
                    cmdline = " ".join(proc.info["cmdline"] or [])
                    if self.user_data_dir in cmdline:
                        self.logger.info(
                            f"Killing orphaned Chrome (PID {proc.pid})"
                        )
                        proc.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

            if os.path.exists(self.user_data_dir):
                try:
                    shutil.rmtree(self.user_data_dir, ignore_errors=True)
                    self.logger.info(f"Removed user-data-dir: {self.user_data_dir}")
                except Exception as e:
                    self.logger.warning(f"Could not remove {self.user_data_dir}: {e}")

        self.cleanup_stale_tmp_dirs()
        time.sleep(2)

    def kill_stale_chrome(self):
        """
        Kill any leftover Chrome or Chromedriver processes from previous runs.

        Useful to run at startup to ensure a clean state before launching
        a new instance.
        """
        self.logger.info("Killing any stale Chrome/Chromedriver processes...")
        target_names = {"chrome", "chromedriver", "chrome.exe", "chromedriver.exe"}

        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() in target_names:
                    self.logger.info(
                        f"Killing: {proc.info['name']} (PID {proc.info['pid']})"
                    )
                    proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        self.logger.info("Stale Chrome cleanup complete.")

    def cleanup_stale_tmp_dirs(self):
        """
        Remove Chrome temporary directories from /tmp that are no longer
        being used by any running Chrome process.

        Chrome creates temp dirs like /tmp/.com.google.* and
        /tmp/.org.chromium.* that are sometimes left behind after crashes.
        """
        active_cmdlines = []
        for proc in psutil.process_iter(["pid", "cmdline", "name"]):
            try:
                if proc.info["name"] and "chrome" in proc.info["name"].lower():
                    active_cmdlines.append(" ".join(proc.info["cmdline"] or []))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        for pattern in ["/tmp/.com.google*", "/tmp/.org.chromium*"]:
            for path in glob.glob(pattern):
                if not any(path in cmd for cmd in active_cmdlines):
                    try:
                        shutil.rmtree(path, ignore_errors=True)
                        self.logger.info(f"Removed stale Chrome tmp dir: {path}")
                    except Exception as e:
                        self.logger.warning(f"Failed to remove {path}: {e}")

    def launch_with_proxy_uc(self, proxy_url, user_agent=None):
        """
        Launch Chrome using undetected-chromedriver (UC) with a proxy server.

        UC mode is harder for websites to detect as automation.
        Proxy URL format: http://user:pass@host:port or http://host:port

        Args:
            proxy_url:   Full proxy URL including optional credentials.
            user_agent:  Custom user agent string (currently unused — reserved).

        Returns:
            The active WebDriver instance.

        Raises:
            Exception: If the driver fails to launch.
        """
        self.logger.info(f"Launching UC WebDriver with proxy: {proxy_url}")

        try:
            parsed     = urlparse(proxy_url)
            proxy_host = parsed.hostname
            proxy_port = parsed.port
            proxy_user = parsed.username
            proxy_pass = parsed.password

            proxy_auth = f"{proxy_user}:{proxy_pass}@" if proxy_user and proxy_pass else ""
            proxy_str  = f"{proxy_auth}{proxy_host}:{proxy_port}"

            options = uc.ChromeOptions()
            options.add_argument(f"--proxy-server=http://{proxy_str}")
            options.add_argument("--no-sandbox")
            options.add_argument("--disable-dev-shm-usage")
            options.add_argument("--disable-gpu")
            options.add_argument("--start-maximized")
            options.add_argument("--ignore-certificate-errors")
            options.add_argument("--blink-settings=imagesEnabled=false")
            options.add_argument("--disable-blink-features=AutomationControlled")

            prefs = {
                "profile.managed_default_content_settings.images": 2,
                "profile.managed_default_content_settings.stylesheets": 2,
                "profile.managed_default_content_settings.fonts": 2,
            }
            options.add_experimental_option("prefs", prefs)

            if self.headless:
                options.add_argument("--headless=new")

            if self.user_data_dir:
                options.add_argument(f"--user-data-dir={self.user_data_dir}")
                options.add_argument("--profile-directory=Default")

            self.driver = uc.Chrome(options=options, use_subprocess=False)
            self.logger.info("UC WebDriver with proxy launched successfully")
            return self.driver

        except Exception as e:
            self.logger.error(f"Failed to launch UC WebDriver with proxy: {e}")
            raise
