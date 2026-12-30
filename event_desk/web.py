"""Find a company on the public web by its email domain, using Wikidata (free, no key)."""
import json
import re
import time
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

API = "https://www.wikidata.org/w/api.php"
TIMEOUT = 10
# Anyone can have an address here, so the domain says nothing about the person's employer.
PERSONAL = {"gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com", "live.com", "webmail.co.za"}


def get(**params):
    request = Request(f"{API}?{urlencode({**params, 'format': 'json'})}",
                      headers={"User-Agent": "company-lookup-demo/1.0"})
    with urlopen(request, timeout=TIMEOUT) as reply:
        data = json.load(reply)
    if "error" in data:  # Wikidata reports some errors inside a normal reply
        raise ConnectionError(f"Wikidata: {data['error'].get('info', 'unknown error')}")
    return data


def get_with_retry(**params):
    try:
        return get(**params)
    except OSError as error:  # covers no internet, timeouts and "too busy"
        print(f"  web lookup failed, trying once more: {error}")
        time.sleep(2)
        return get(**params)


def find_company(domain):
    """Return (name, source id), or (None, None) if there is no match. A failed search raises an error."""
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", domain):
        raise ValueError(f"'{domain}' is not a domain. Send only the part after the @.")
    if domain in PERSONAL or domain.endswith(".example"):  # .example is reserved and never a real company
        return None, None
    hits = get_with_retry(action="query", list="search", srsearch=domain, srlimit=10)["query"]["search"]
    ids = [h["title"] for h in hits]
    if not ids:
        return None, None
    items = get_with_retry(action="wbgetentities", ids="|".join(ids), props="labels|claims",
                           languages="en|mul")["entities"]
    for i in ids:  # best search result first
        labels = items[i].get("labels", {})
        label = labels.get("en") or labels.get("mul")
        sites = [c["mainsnak"].get("datavalue", {}).get("value", "")
                 for c in items[i].get("claims", {}).get("P856", []) if c["rank"] != "deprecated"]
        # P856 is the official website. A similar name is not enough: the domain must be the same.
        if label and domain in {(urlparse(s).hostname or "").removeprefix("www.") for s in sites}:
            return label["value"], f"web:wikidata.org/wiki/{i}"
    return None, None
