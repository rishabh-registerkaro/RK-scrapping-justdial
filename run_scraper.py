# run_scraper.py
from scraper.justdial_scraper import JustDialScraper

if __name__ == "__main__":
    url = input("Enter JustDial URL: ")
    scraper = JustDialScraper(headless=True)
    # Scrape all available data in mainContent (no limit)
    scraper.scrape_full(url, max_cards=None)
    print("Scraping completed! Check output/ folder.")