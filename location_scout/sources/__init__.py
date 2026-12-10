"""Source adapters. Each returns listings as plain dicts with the same keys:

source, id, url, title, description, captions[list], features[list], amenities[list], access,
zip, neighborhood, lat, lng, manhattan(bool), price_hr, price_note, min_hours, max_attendees,
size_sqft, ceiling_ft, photos[list of {url, caption}], rating, reviews, bookings, host,
host_response, availability{status, detail}, instant_book, kind
"""


def blank(source: str, id_: str, url: str) -> dict:
    return {
        "source": source, "id": id_, "url": url, "title": "", "description": "", "captions": [],
        "features": [], "amenities": [], "access": "", "zip": "", "neighborhood": "", "address": "",
        "lat": None, "lng": None, "manhattan": False, "price_hr": None, "price_note": "",
        "min_hours": None, "max_attendees": None, "size_sqft": None, "ceiling_ft": None,
        "photos": [], "rating": None, "reviews": None, "bookings": None, "host": "",
        "host_response": "", "availability": {"status": "UNKNOWN", "detail": ""},
        "instant_book": "", "kind": "", "enriched": False, "errors": [],
    }
