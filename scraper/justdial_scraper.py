# scraper/justdial_scraper.py
import os
import re
import time
import json
import logging
import stat
import subprocess
import shutil
import hashlib
from datetime import datetime
from typing import Dict, List, Optional
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager
from webdriver_manager.chrome import ChromeType
from bs4 import BeautifulSoup
import platform

from .utils import create_slug, parse_justdial_city_from_url, parse_location_and_sublocation_from_url

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class JustDialScraper:
    def __init__(self, headless: bool = True, max_scrolls: int = 200):
        self.headless = headless
        self.max_scrolls = max_scrolls
        self.driver = None
        self.wait = None
        self.scraped_ids = set()
        self.location = None  # Main location (city) like "Gurugram", "Mumbai"
        self.sublocation = None  # Sublocation like "Sector-18", "Andheri East"

    def _get_chromedriver_path(self):
        """Get latest ChromeDriver path and fix permissions if needed. Clears cache on every start to ensure fresh install."""
        try:
            # Clear cache on every start to force fresh install
            cache_path = os.path.expanduser('~/.wdm/drivers/chromedriver')
            if os.path.exists(cache_path):
                try:
                    shutil.rmtree(cache_path)
                    logger.info("Cleared ChromeDriver cache for fresh install")
                except Exception as e:
                    logger.warning(f"Could not clear cache (may not exist): {e}")
            
            # Install latest ChromeDriver (fresh download)
            logger.info("Installing latest ChromeDriver (fresh install)...")
            driver_path = ChromeDriverManager().install()
            logger.info(f"ChromeDriverManager returned path: {driver_path}")
            
            # Fix THIRD_PARTY_NOTICES issue
            if 'THIRD_PARTY_NOTICES' in driver_path:
                fixed_path = driver_path.replace('THIRD_PARTY_NOTICES.chromedriver', 'chromedriver')
                if os.path.exists(fixed_path):
                    logger.info(f"Fixed THIRD_PARTY_NOTICES path: {fixed_path}")
                    driver_path = fixed_path
            
            # Verify it's a binary file
            if os.path.exists(driver_path):
                try:
                    with open(driver_path, 'rb') as f:
                        header = f.read(4)
                        # Check for binary formats:
                        # - ELF (Linux): \x7fELF
                        # - Mach-O (macOS): \xcf\xfa\xed\xfe (64-bit) or \xce\xfa\xed\xfe (32-bit)
                        # - PE (Windows): MZ\x90\x00
                        is_binary = (
                            header.startswith(b'\x7fELF') or  # Linux
                            header.startswith(b'\xcf\xfa\xed\xfe') or  # macOS 64-bit
                            header.startswith(b'\xce\xfa\xed\xfe') or  # macOS 32-bit
                            header.startswith(b'MZ\x90\x00')  # Windows
                        )
                        
                        if not is_binary:
                            logger.warning(f"Path {driver_path} is not a recognized binary, searching for actual chromedriver...")
                            # Not a binary, search for the actual chromedriver
                            driver_dir = os.path.dirname(driver_path)
                            if platform.system() == 'Darwin':
                                possible_paths = [
                                    os.path.join(driver_dir, 'chromedriver'),
                                    os.path.join(driver_dir, 'chromedriver-mac-arm64', 'chromedriver'),
                                    os.path.join(driver_dir, 'chromedriver-mac-x64', 'chromedriver'),
                                ]
                                for path in possible_paths:
                                    if os.path.exists(path):
                                        try:
                                            with open(path, 'rb') as f2:
                                                h = f2.read(4)
                                                if (h.startswith(b'\x7fELF') or 
                                                    h.startswith(b'\xcf\xfa\xed\xfe') or 
                                                    h.startswith(b'\xce\xfa\xed\xfe')):
                                                    logger.info(f"Found valid chromedriver at: {path}")
                                                    driver_path = path
                                                    break
                                        except:
                                            continue
                        else:
                            logger.info(f"Verified binary format for: {driver_path}")
                except Exception as e:
                    logger.warning(f"Error checking binary: {e}")
            
            # Fix permissions - always ensure executable
            if os.path.exists(driver_path):
                try:
                    # Set execute permissions
                    os.chmod(driver_path, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
                    logger.info(f"Set execute permissions on: {driver_path}")
                    
                    # Remove macOS quarantine attribute
                    if platform.system() == 'Darwin':
                        try:
                            result = subprocess.run(['xattr', '-d', 'com.apple.quarantine', driver_path], 
                                                 capture_output=True, check=False, timeout=5)
                            if result.returncode == 0:
                                logger.info("Removed quarantine attribute")
                        except Exception as qe:
                            logger.debug(f"Quarantine removal (may not be needed): {qe}")
                except Exception as e:
                    logger.warning(f"Could not fix permissions: {e}")
            else:
                raise Exception(f"ChromeDriver path does not exist: {driver_path}")
            
            # Final verification
            if not os.access(driver_path, os.X_OK):
                logger.warning("ChromeDriver still not executable after fixing permissions")
                raise Exception(f"ChromeDriver at {driver_path} is not executable")
            
            logger.info(f"ChromeDriver ready at: {driver_path}")
            return driver_path
        except Exception as e:
            logger.error(f"Error getting ChromeDriver path: {e}")
            raise

    def setup_driver(self):
        """Setup ChromeDriver with proper error handling and permissions."""
        options = Options()
        
        if self.headless:
            options.add_argument("--headless=new")
        
        # Stability options
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--disable-gpu")
        options.add_argument("--window-size=1920,1080")
        options.add_argument("--start-maximized")
        
        # User agent
        options.add_argument('--user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')
        
        # Experimental options
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)

        max_retries = 3
        for attempt in range(max_retries):
            try:
                # Get ChromeDriver path with automatic fixes
                chromedriver_path = self._get_chromedriver_path()
                logger.info(f"Using ChromeDriver at: {chromedriver_path}")
                
                # Ensure permissions are correct
                if not os.access(chromedriver_path, os.X_OK):
                    logger.warning("ChromeDriver not executable, fixing permissions...")
                    os.chmod(chromedriver_path, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
                
                # Create service
                service = Service(chromedriver_path)
                
                # Initialize driver
                self.driver = webdriver.Chrome(service=service, options=options)
                
                # Set timeouts
                self.driver.set_page_load_timeout(30)
                self.driver.implicitly_wait(10)
                
                # Stealth script
                self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => false});")
                self.wait = WebDriverWait(self.driver, 15)
                
                logger.info("ChromeDriver initialized successfully")
                return
                
            except Exception as e:
                error_msg = str(e)
                logger.error(f"ChromeDriver setup attempt {attempt + 1}/{max_retries} failed: {error_msg}")
                
                if attempt < max_retries - 1:
                    # Handle permission errors
                    if 'Permission denied' in error_msg or 'wrong permissions' in error_msg.lower():
                        logger.info("Fixing permissions and retrying...")
                        try:
                            chromedriver_path = self._get_chromedriver_path()
                            os.chmod(chromedriver_path, stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)
                            if platform.system() == 'Darwin':
                                subprocess.run(['xattr', '-d', 'com.apple.quarantine', chromedriver_path], 
                                             capture_output=True, check=False, timeout=5)
                            time.sleep(1)
                            continue
                        except Exception as fix_error:
                            logger.error(f"Error fixing permissions: {fix_error}")
                    
                    # Handle path issues - clear cache and reinstall
                    elif 'THIRD_PARTY_NOTICES' in error_msg or 'Exec format error' in error_msg:
                        logger.info("Clearing cache and reinstalling ChromeDriver...")
                        try:
                            cache_path = os.path.expanduser('~/.wdm/drivers/chromedriver')
                            if os.path.exists(cache_path):
                                shutil.rmtree(cache_path)
                                logger.info("Cache cleared, will reinstall on next attempt")
                                time.sleep(2)
                                continue
                        except Exception as clear_error:
                            logger.error(f"Error clearing cache: {clear_error}")
                    
                    # Generic retry for other errors
                    else:
                        logger.info(f"Retrying in 2 seconds... (attempt {attempt + 1}/{max_retries})")
                        time.sleep(2)
                        continue
                
                # If all retries failed, raise the exception
                if attempt == max_retries - 1:
                    raise Exception(f"Failed to initialize ChromeDriver after {max_retries} attempts: {error_msg}")

    def human_scroll(self):
        self.driver.execute_script("window.scrollBy(0, 1000);")
        time.sleep(1.3 + (time.time() % 0.7))

    def extract_card(self, card) -> Optional[Dict]:
        try:
            # 1. Get card ID (e.g., from id="011PXX11.XX11.140411195806.N7E2")
            cid = card.get('id')

            # 2. Extract detail URL from <a class="resultbox_title_anchorbox">
            link = card.select_one('h2 a.resultbox_title_anchorbox') or card.select_one('a.resultbox_title_anchorbox')
            detail_url = ""

            if link and link.get('href'):
                href = link['href'].split('?')[0].rstrip('/')  # Clean query params
                detail_url = href if href.startswith('http') else f"https://www.justdial.com{href}"

                # 3. Fallback: Extract ID from URL if not in card
                if not cid:
                    match = re.search(r'/([^/]+)_BZDET$', href)
                    if match:
                        cid = match.group(1).replace('-', '.')

            # Skip if no ID or already scraped
            if not cid or cid in self.scraped_ids:
                return None
            self.scraped_ids.add(cid)

            # 4. Business Name — from <h3> inside the anchor
            name_elem = link.find('h3') if link else card.select_one('h3')
            business_name = name_elem.get_text(strip=True) if name_elem else ""

            # 5. Rating
            rating_elem = card.select_one('.resultbox_totalrate, .rating')
            rating = ""
            if rating_elem:
                rating_text = rating_elem.get_text(strip=True)
                rating = re.sub(r'[^0-9.]', '', rating_text)  # Extract number only

            # 6. Ratings Count
            ratings_count_elem = card.select_one('.resultbox_countrate, .rt_count')
            ratings_count = ratings_count_elem.get_text(strip=True) if ratings_count_elem else ""

            # 7. Location
            location_elem = card.select_one('.locatcity, .store_address')
            location = location_elem.get_text(strip=True) if location_elem else ""

            # 8. Phone
            phone_elem = card.select_one('.callcontent, .cont_fl_rt, .callNowAnchor')
            phone = ""
            if phone_elem:
                phone_text = phone_elem.get_text(strip=True)
                phone = re.sub(r'Show Number|Call|WhatsApp|[^\d+]', '', phone_text).strip()

            # 9. Services
            services = [
                s.get_text(strip=True) for s in card.select('.amenities_tabs, .service_tags, .amenities_anchor')
                if s.get_text(strip=True).strip()
            ]

            # 10. Verified
            is_verified = bool(card.select_one('.results_jdverified, .jd_verified, .jd-verified'))

            # 11. Review Highlight
            review_highlight = ""
            rh = card.select_one('.reviewcomment .fw700, .reviewcomment b')
            if rh:
                review_highlight = rh.get_text(strip=True).strip('"')

            # 12. Suggestions
            suggestions = ""
            sug = card.select_one('.reviewcomment .ml-5:last-child, .reviewcomment span:last-child')
            if sug and sug.get_text(strip=True) != review_highlight:
                suggestions = sug.get_text(strip=True)

            # 13. Recent Enquiries
            recent_enquiries = ""
            re_elem = card.select_one('.btnresponse .font12, .enquiry-count, .recent-enquiry')
            if re_elem:
                recent_enquiries = re_elem.get_text(strip=True)

            # 14. Tag (Top Search / Trending)
            tag = ""
            tag_elem = card.select_one('.imgtag_icon, .imgtag_box')
            if tag_elem:
                style = tag_elem.get('style', '')
                if 'topsearch' in style:
                    tag = "Top Search"
                elif 'trending' in style:
                    tag = "Trending"

            # 15. Images (src, data-src, srcset)
            images = set()
            for img in card.select('.resultbox_image, .slideshowSlider img, .store_img img, img[src*="jdmagicbox"]'):
                # From src / data-src
                src = img.get('src') or img.get('data-src') or img.get('data-lazy-src') or ""
                if src and 'jdmagicbox.com' in src and 'data:image' not in src:
                    clean = src.split('?')[0]
                    images.add(clean)

                # From srcset
                srcset = img.get('srcset', '')
                if srcset:
                    for part in srcset.split(','):
                        url = part.strip().split()[0]
                        if url and 'jdmagicbox.com' in url:
                            clean = url.split('?')[0]
                            images.add(clean)

            # Create slug for stableId
            slug = create_slug(business_name, location)
            
            # Generate uniqueId from business data
            unique_content = f"{cid}{business_name}{detail_url}".encode('utf-8')
            unique_id = hashlib.sha256(unique_content).hexdigest()
            
            return {
                "id": cid,
                "businessName": business_name,
                "rating": rating,
                "ratingsCount": ratings_count,
                "location": location,
                "phone": phone,
                "services": services,
                "reviewHighlight": review_highlight,
                "suggestions": suggestions,
                "isVerified": is_verified,
                "detailUrl": detail_url,
                "images": list(images),
                "recentEnquiries": recent_enquiries,
                "tag": tag,
                "slug": slug,
                "detailPage": None,
                "uniqueId": unique_id,
                "description": "",
                "stableId": slug,
                "metaInfo": {
                    "city": (self.location or "").lower(),
                    "sublocation": (self.sublocation or "").lower() if self.sublocation and self.sublocation != "all" else None
                },
                "city": (self.location or "").lower(),
                "source": "justdial",
                "status": "active"
            }

        except Exception as e:
            logger.warning(f"Card parse error: {e}")
            return None

    def scrape_detail_page(self, url: str) -> Optional[Dict]:
        try:
            logger.info(f"Scraping detail page: {url}")
            self.driver.get(url)
            self.wait.until(EC.presence_of_element_located((By.TAG_NAME, "body")))
            time.sleep(3)
            soup = BeautifulSoup(self.driver.page_source, 'lxml')

            data = {
                "photos": [],
                "quickInfo": {},
                "services": [],
                "keyInsights": {"liked": [], "improvements": []},
                "contactInfo": {"address": "", "phone": "", "website": "", "gstin": "", "timings": {}}
            }

            # Photos - comprehensive extraction from multiple sources
            photo_set = set()
            
            # Main carousel/slider images
            for img in soup.select('.carousel_item img, .slideshowSlider img, .jddtl_slider_box img, [data-tab-id*="Photos"] img, .gallery_img img'):
                src = img.get('src') or img.get('data-src') or img.get('data-lazy-src') or ""
                if src and ('content.jdmagicbox.com' in src or 'images.jdmagicbox.com' in src) and 'data:image' not in src:
                    clean_url = src.split('?')[0]
                    photo_set.add(clean_url)
            
            # Check srcset attributes
            for img in soup.select('img[srcset*="jdmagicbox"], img[srcset*="content.jdmagicbox"], img[srcset*="images.jdmagicbox"]'):
                srcset = img.get('srcset', '')
                if srcset:
                    for src_item in srcset.split(','):
                        url_part = src_item.strip().split()[0] if src_item.strip().split() else ''
                        if url_part and ('content.jdmagicbox.com' in url_part or 'images.jdmagicbox.com' in url_part):
                            clean_url = url_part.split('?')[0]
                            photo_set.add(clean_url)
            
            # Also check all images with jdmagicbox in src
            for img in soup.select('img[src*="jdmagicbox"], img[src*="content.jdmagicbox"], img[src*="images.jdmagicbox"]'):
                src = img.get('src') or img.get('data-src') or img.get('data-lazy-src') or ""
                if src and ('content.jdmagicbox.com' in src or 'images.jdmagicbox.com' in src) and 'data:image' not in src:
                    clean_url = src.split('?')[0]
                    photo_set.add(clean_url)
            
            data["photos"] = list(photo_set)

            # Contact
            addr = soup.select_one('.vendorinfo_address, .comp-info .address')
            data["contactInfo"]["address"] = addr.get_text(strip=True) if addr else ""

            phone = soup.select_one('.rightaside_number .font16, .callbtn')
            if phone and 'Show Number' not in phone.get_text():
                data["contactInfo"]["phone"] = phone.get_text(strip=True)

            web = soup.find('a', string=re.compile('Visit our Website', re.I))
            if web and web.get('href'):
                data["contactInfo"]["website"] = web['href']

            gst = soup.select_one('.address_gst_icon')
            if gst:
                txt = gst.find_parent().get_text()
                m = re.search(r'GSTIN\s*[:\-]?\s*([A-Z0-9]+)', txt, re.I)
                if m:
                    data["contactInfo"]["gstin"] = m.group(1)

            # Quick Info
            sec = soup.select_one('[data-tab-id*="Business Details"], [data-tab-id*="Quick Info"]')
            if sec:
                summary = sec.find(string=re.compile('business summary', re.I))
                if summary:
                    p = summary.find_next('p')
                    if p:
                        data["quickInfo"]["businessSummary"] = p.get_text(strip=True)

            # Services
            svc_sec = soup.select_one('[data-tab-id*="Services"]')

            if svc_sec:
                for box in svc_sec.select('.amenities_box'):
                    cat = box.select_one('h3, .font18')
                    cat_name = cat.get_text(strip=True) if cat else "Services"
                    items = [i.get_text(strip=True) for i in box.select('.amenities_anchor, .amenities_itembox span')]
                    items = [i for i in items if i and i != ',']
                    if items:
                        data["services"].append({"category": cat_name, "items": items})

            # Key Insights
            ki = soup.select_one('[data-tab-id*="Key Insights"]')
            if ki:
                liked = ki.select('.keyinsight__left:first-child .keyinsight__item')
                data["keyInsights"]["liked"] = [x.get_text(strip=True) for x in liked]
                imp = ki.select('.keyinsight__left:last-child .keyinsight__item')
                data["keyInsights"]["improvements"] = [x.get_text(strip=True) for x in imp]

            # Gallery Tab - extract all photos from gallery
            try:
                base = re.sub(r'/_BZDET.*$', '_BZDET', url.split('?')[0].rstrip('/'))
                gallery_url = f"{base}/gallery?tab=all"
                logger.info(f"Accessing gallery: {gallery_url}")
                self.driver.get(gallery_url)
                time.sleep(3)
                
                try:
                    self.wait.until(EC.presence_of_element_located((By.ID, "gallery-list")))
                except TimeoutException:
                    # Try alternative selectors
                    try:
                        self.wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "[class*='gallery'], [id*='gallery']")))
                    except:
                        logger.warning("Gallery element not found, proceeding anyway...")
                
                time.sleep(2)
                g_soup = BeautifulSoup(self.driver.page_source, 'lxml')
                
                # Extract from gallery list
                for img in g_soup.select('#gallery-list img, [class*="gallery"] img, [id*="gallery"] img'):
                    src = img.get('src') or img.get('data-src') or img.get('data-lazy-src') or ""
                    if src and ('content.jdmagicbox.com' in src or 'images.jdmagicbox.com' in src) and 'data:image' not in src:
                        clean = src.split('?')[0]
                        if clean not in photo_set:
                            photo_set.add(clean)
                            data["photos"].append(clean)
                
                logger.info(f"Extracted {len(data['photos'])} total photos from detail page and gallery")
            except Exception as e:
                logger.warning(f"Gallery extraction failed: {e}")

            return data
        except Exception as e:
            logger.error(f"Detail page error: {e}")
            return None

    def scrape_listings(self, url: str, max_cards: Optional[int] = None) -> List[Dict]:
        # Parse location and sublocation from URL
        self.location, self.sublocation = parse_location_and_sublocation_from_url(url)
        logger.info(f"Parsed location: {self.location}, sublocation: {self.sublocation}")
        
        self.setup_driver()
        try:
            self.driver.get(url)
            self.wait.until(EC.presence_of_element_located((By.ID, "mainContent")))
            time.sleep(3)

            listings = []
            scroll = 0
            no_new = 0

            while scroll < self.max_scrolls and (max_cards is None or len(listings) < max_cards) and no_new < 6:
                soup = BeautifulSoup(self.driver.page_source, 'lxml')
                # Include .resultbox_info which is the actual card container
                cards = soup.select('#mainContent .resultbox_info, #mainContent .resultbox[id], .store-details')
                old_count = len(listings)

                for card in cards:
                    # Skip if max_cards limit reached (only if max_cards is set)
                    if max_cards is not None and len(listings) >= max_cards:
                        break
                    item = self.extract_card(card)
                    if item:
                        listings.append(item)

                if len(listings) == old_count:
                    no_new += 1
                else:
                    no_new = 0

                self.human_scroll()
                scroll += 1

            return listings
        except Exception as e:
            logger.error(f"Listing scrape failed: {e}")
            raise

    def scrape_full(self, url: str, max_cards: Optional[int] = None) -> Dict:
        city = parse_justdial_city_from_url(url)
        
        # Parse location and sublocation from URL
        self.location, self.sublocation = parse_location_and_sublocation_from_url(url)
        logger.info(f"Parsed location: {self.location}, sublocation: {self.sublocation}")
        
        # Scrape listings first
        self.setup_driver()
        try:
            self.driver.get(url)
            self.wait.until(EC.presence_of_element_located((By.ID, "mainContent")))
            time.sleep(3)

            listings = []
            scroll = 0
            no_new = 0

            while scroll < self.max_scrolls and (max_cards is None or len(listings) < max_cards) and no_new < 6:
                soup = BeautifulSoup(self.driver.page_source, 'lxml')
                # Include .resultbox_info which is the actual card container
                cards = soup.select('#mainContent .resultbox_info, #mainContent .resultbox[id], .store-details')
                old_count = len(listings)

                for card in cards:
                    # Skip if max_cards limit reached (only if max_cards is set)
                    if max_cards is not None and len(listings) >= max_cards:
                        break
                    item = self.extract_card(card)
                    if item:
                        listings.append(item)

                if len(listings) == old_count:
                    no_new += 1
                else:
                    no_new = 0

                self.human_scroll()
                scroll += 1
        except Exception as e:
            logger.error(f"Error scraping listings: {e}")
            raise
        finally:
            # Keep driver open for detail pages
            pass

        # Scrape detail pages using the same driver
        try:
            detail_count = 0
            for idx, item in enumerate(listings):
                if item.get("detailUrl"):
                    detail_count += 1
                    logger.info(f"Scraping detail page {detail_count}/{len([x for x in listings if x.get('detailUrl')])}: {item['businessName']}")
                    detail = self.scrape_detail_page(item["detailUrl"])
                    if detail:
                        item["detailPage"] = detail
                        logger.info(f"  ✓ Extracted {len(detail.get('photos', []))} photos and detail data")
                    else:
                        logger.warning(f"  ✗ Failed to extract detail data")
                    time.sleep(1.5)  # Small delay between requests
        finally:
            # Close driver after all detail pages are scraped
            if self.driver:
                self.driver.quit()
                self.driver = None

        total = len(listings)
        scraped_at = datetime.utcnow().isoformat() + "Z"
        
        # Add timestamp fields to each listing
        for listing in listings:
            listing["publishedInDb"] = scraped_at
            listing["createdAt"] = scraped_at
            listing["updatedAt"] = scraped_at
            listing["lastSeen"] = scraped_at
        
        result = {
            "success": True,
            "city": (self.location or city).lower(),
            "totalCount": total,
            "scrapedAt": scraped_at,
            "source": "justdial",
            "data": listings
        }

        os.makedirs("output", exist_ok=True)
        # Format: ca-services-{location}-{sublocation}.json
        # If sublocation is "all", omit it from filename
        safe_location = re.sub(r'[^\w\-]', '', (self.location or city).lower().replace(' ', '-'))
        
        if self.sublocation and self.sublocation.lower() != "all" and self.sublocation.lower() != "unknown":
            safe_sublocation = re.sub(r'[^\w\-]', '', self.sublocation.lower().replace(' ', '-'))
            filename = f"ca-services-{safe_location}-{safe_sublocation}.json"
        else:
            filename = f"ca-services-{safe_location}.json"
        with open(f"output/{filename}", 'w', encoding='utf-8') as f:
            json.dump(result, f, indent=2, ensure_ascii=False)

        return result