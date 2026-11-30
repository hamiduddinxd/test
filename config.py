BASE_URL = "https://mathabhanga.com"

FEED_TITLE = "দৈনিক মাথাভাঙ্গা"
FEED_DESCRIPTION = "দৈনিক মাথাভাঙ্গার সর্বশেষ সংবাদ"
FEED_LINK = BASE_URL

OUTPUT_FILE = "output/mathabhanga.xml"
DATABASE_FILE = "data/news.json"

REQUEST_TIMEOUT = 20
REQUEST_DELAY = 1.5
MAX_PAGES_PER_CATEGORY = 5
MAX_FEED_ITEMS = 500

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) "
    "AppleWebKit/537.36 Chrome/131.0 Safari/537.36"
)

# These names are matched against the website navigation.
# Add or remove labels according to the site's current menu.
CATEGORY_NAMES = [
    "শীর্ষ সংবাদ",
    "এলাকার খবর",
    "দেশের খবর",
    "খেলার পাতা",
    "বিনোদন",
    "সাহিত্য পাতা",
    "সম্পাদকীয়",
    "মতামত",
    "অন্যান্য",
    "কৃষি সংবাদ",
    "বিশ্ব সংবাদ",
    "বিশেষ প্রতিবেদন",
    "ভিডিও",
    "শটস",
]
