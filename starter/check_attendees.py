"""Clean and check an attendee list. Made-up data, no API key needed.
Run:  python check_attendees.py            (normal)
      python check_attendees.py --broken   (the company lookup fails)"""
import sys

CALENDAR = [{"name": "Thandi Mokoena", "email": "THANDI@acme.example", "company": ""},
            {"name": "James Reed", "email": "james@northwind.example", "company": "Northwind"}]
EMAILS = [{"name": " thandi  mokoena ", "email": "thandi@acme.example", "company": "Acme Ltd"},
          {"name": "Priya Shah", "email": "", "company": "Contoso"}]
COMPANIES = {"acme.example": "Acme Ltd", "northwind.example": "Northwind Traders"}

def lookup_company(domain, broken=False):
    if broken:
        raise ConnectionError("company lookup is down")
    return COMPANIES.get(domain)

def run(broken=False):
    people = {}
    for source, rows in (("calendar", CALENDAR), ("email", EMAILS)):
        for row in rows:
            name = " ".join(row["name"].split()).title()      # clean
            email = row["email"].strip().lower()
            person = people.setdefault(email or name, {       # remove duplicates
                "name": name, "email": email, "company": "", "sources": [], "flags": []})
            person["company"] = person["company"] or row["company"]
            person["sources"].append(source)
    for p in people.values():                                 # verify
        if not p["email"]:
            p["flags"].append("missing email")
            continue
        try:
            official = lookup_company(p["email"].split("@")[-1], broken)
        except ConnectionError as error:                      # never hide an error
            p["flags"].append(f"not verified: {error}")
            continue
        if official is None:
            p["flags"].append("company not found")
        elif official != p["company"]:
            p["flags"].append(f"company corrected from '{p['company']}'")
            p["company"] = official
    return list(people.values())

if __name__ == "__main__":
    for p in run(broken="--broken" in sys.argv):
        print(f"{p['name']:<15} | {p['email'] or '-':<24} | {p['company']:<18} | "
              f"{'+'.join(p['sources']):<14} | {'; '.join(p['flags']) or 'OK'}")
