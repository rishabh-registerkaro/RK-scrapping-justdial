# api/justdial_api.py
from flask import Flask, request, jsonify
import logging
from scraper.justdial_scraper import JustDialScraper

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@app.route('/api/justdial/listings', methods=['POST'])
def scrape_api():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "JSON body required"}), 400

        url = data.get('url')
        max_cards = data.get('max_cards', 30)

        if not url or 'justdial.com' not in url:
            return jsonify({"success": False, "error": "Valid JustDial URL required"}), 400

        scraper = JustDialScraper(headless=True)
        result = scraper.scrape_full(url, max_cards=max_cards)
        return jsonify(result)

    except Exception as e:
        logger.error(f"API Error: {e}")
        return jsonify({"success": False, "error": str(e)}), 500

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "healthy"}), 200

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)