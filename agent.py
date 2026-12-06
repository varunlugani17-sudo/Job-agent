"""Finance job agent (CA fresher, 0-2 yrs): fetch -> filter -> score -> jobs.json -> Telegram."""
import json, os, re, datetime as dt
from pathlib import Path
import requests

NOW = dt.datetime.now(dt.timezone.utc)
LOCATIONS = ["india", "mumbai", "bengaluru", "bangalore", "gurgaon", "gurugram", "hyderabad",
             "pune", "chennai", "delhi", "noida", "kolkata", "remote"]
INCLUDE = ["finance", "fp&a", "fpa", "financial planning", "financial analyst", "accounting",
           "accountant", "controller", "controllership", "treasury", "tax", "reporting",
           "record to report", "r2r", "business finance", "cost", "chartered accountant", "ca "]
EXCLUDE = ["senior", "sr.", "sr ", "lead", "manager", "head", "director", "vp ", "vice president",
           "principal", "associate director", "intern", "audit"]
FRESHER = ["analyst", "graduate", "trainee", "fresher", "associate", "development program",
           "entry", "junior", "chartered", "ca "]
MNCS = ["jpmorgan", "j.p. morgan", "citi", "goldman", "morgan stanley", "hsbc", "standard chartered",
        "barclays", "american express", "amazon", "microsoft", "google", "unilever", "nestle",
        "procter", "p&g", "siemens", "bosch", "shell", "bp ", "diageo", "coca-cola", "pepsico",
        "accenture", "ibm", "oracle", "sap", "dell", "hp ", "philips", "honeywell", "3m", "cargill",
        "l'oreal", "mondelez", "gsk", "pfizer", "novartis", "abbott", "maersk", "dhl", "vodafone",
        "mastercard", "visa", "paypal", "wells fargo", "deutsche", "bnp", "ubs", "schneider", "abb",
        "ericsson", "nokia", "cisco", "adobe", "walmart", "nike", "blackrock", "fidelity",
        "state street", "nomura", "mufg", "colgate"]

# Direct company career sites (best: link goes to the company's own portal)
WORKDAY = []     # {"name": "Dell", "host": "xyz.wd1.myworkdayjobs.com", "tenant": "xyz", "site": "Careers"}
GREENHOUSE = []  # {"name": "Company", "token": "boardtoken"}
LEVER = []       # {"name": "Company", "slug": "companyslug"}

SEEN_FILE = Path("seen.json")
TG_TOKEN, TG_CHAT = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
ADZUNA_ID, ADZUNA_KEY = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
DASH = os.environ.get("DASHBOARD_URL", "")


def title_ok(t):
    t = t.lower() + " "
    return any(k in t for k in INCLUDE) and not any(k in t for k in EXCLUDE)


def loc_ok(l):
    l = (l or "").lower()
    return not l or any(k in l for k in LOCATIONS)


def exp_ok(text):
    """Drop postings whose text asks for 3+ years (approximate)."""
    nums = [int(n) for n in re.findall(r"(\d{1,2})\s*\+?\s*(?:-|to)?\s*\d{0,2}\s*\+?\s*(?:years|yrs)", (text or "").lower())]
    return not nums or min(nums) < 3


def is_mnc(company):
    return any(m in (company or "").lower() + " " for m in MNCS)


def score(j):
    t = j["title"].lower() + " "
    return 3 * is_mnc(j["company"]) + 2 * any(k in t for k in FRESHER) + 2 * ("fp&a" in t or "financial planning" in t)


def ago_text_to_iso(s):
    s = (s or "").lower()
    if "today" in s:
        return NOW.isoformat()
    m = re.search(r"(\d+)", s)
    return (NOW - dt.timedelta(days=int(m.group(1)))).isoformat() if m else ""


def workday():
    for c in WORKDAY:
        try:
            r = requests.post(f"https://{c['host']}/wday/cxs/{c['tenant']}/{c['site']}/jobs",
                              json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "finance"}, timeout=30)
            for j in r.json().get("jobPostings", []):
                yield dict(id=f"wd:{c['name']}:{j['externalPath']}", title=j["title"], company=c["name"],
                           loc=j.get("locationsText", ""), posted=ago_text_to_iso(j.get("postedOn")), snippet="",
                           salary="", source="Company site",
                           link=f"https://{c['host']}/en-US/{c['site']}{j['externalPath']}")
        except Exception as e:
            print("workday fail", c["name"], e)


def greenhouse():
    for c in GREENHOUSE:
        try:
            r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{c['token']}/jobs", timeout=30)
            for j in r.json().get("jobs", []):
                yield dict(id=f"gh:{j['id']}", title=j["title"], company=c["name"], salary="", snippet="",
                           loc=j.get("location", {}).get("name", ""), posted=j.get("updated_at", ""),
                           source="Company site", link=j["absolute_url"])
        except Exception as e:
            print("greenhouse fail", c["name"], e)


def lever():
    for c in LEVER:
        try:
            for j in requests.get(f"https://api.lever.co/v0/postings/{c['slug']}?mode=json", timeout=30).json():
                ts = dt.datetime.fromtimestamp(j["createdAt"] / 1000, dt.timezone.utc).isoformat()
                yield dict(id=f"lv:{j['id']}", title=j["text"], company=c["name"], salary="",
                           loc=j.get("categories", {}).get("location", ""), posted=ts,
                           snippet=(j.get("descriptionPlain") or "")[:400], source="Company site", link=j["hostedUrl"])
        except Exception as e:
            print("lever fail", c["name"], e)


def adzuna():
    if not (ADZUNA_ID and ADZUNA_KEY):
        return
    for q in ["finance chartered accountant fresher", "fp&a analyst", "financial reporting analyst", "accounting analyst CA"]:
        try:
            r = requests.get("https://api.adzuna.com/v1/api/jobs/in/search/1",
                             params=dict(app_id=ADZUNA_ID, app_key=ADZUNA_KEY, what=q, results_per_page=50,
                                         sort_by="date", max_days_old=14), timeout=30)
            for j in r.json().get("results", []):
                co = j.get("company", {}).get("display_name", "")
                if not is_mnc(co):
                    continue
                sal = ""
                if j.get("salary_min") and str(j.get("salary_is_predicted")) == "0":
                    sal = f"{int(j['salary_min']):,}-{int(j.get('salary_max') or j['salary_min']):,}"
                yield dict(id=f"az:{j['id']}", title=j["title"], company=co, salary=sal,
                           loc=j.get("location", {}).get("display_name", ""), posted=j.get("created", ""),
                           snippet=(j.get("description") or "")[:400], source="Job board", link=j["redirect_url"])
        except Exception as e:
            print("adzuna fail", q, e)


def notify(j):
    text = (f"🆕 {j['title']}\n🏢 {j['company']} · 📍 {j['loc'] or 'India'}\n"
            f"🗓 Posted: {j['posted'][:10] or 'n/a'}\n🔗 Apply: {j['link']}" + (f"\n📋 Dashboard: {DASH}" if DASH else ""))
    if not (TG_TOKEN and TG_CHAT):
        return print(text, "\n")
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data={"chat_id": TG_CHAT, "text": text}, timeout=30)


def main():
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    if isinstance(seen, list):  # migrate old format
        seen = {i: NOW.isoformat() for i in seen}
    found, new = {}, []
    for src in (workday, greenhouse, lever, adzuna):
        for j in src():
            if j["id"] in found or not title_ok(j["title"]) or not loc_ok(j["loc"]) or not exp_ok(j["snippet"]):
                continue
            if j["id"] not in seen:
                seen[j["id"]] = NOW.isoformat()
                new.append(j)
            j["first_seen"], j["score"] = seen[j["id"]], score(j)
            found[j["id"]] = j
    jobs = sorted(found.values(), key=lambda x: (x["score"], x["posted"]), reverse=True)
    new.sort(key=lambda x: x["score"], reverse=True)
    for j in new[:8]:
        notify(j)
    if len(new) > 8 and TG_TOKEN and TG_CHAT:
        requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                      data={"chat_id": TG_CHAT, "text": f"+{len(new) - 8} more new openings: {DASH}"}, timeout=30)
    SEEN_FILE.write_text(json.dumps(seen))
    Path("jobs.json").write_text(json.dumps({"updated": NOW.isoformat(), "jobs": jobs}))
    print(f"{len(jobs)} matches, {len(new)} new")


if __name__ == "__main__":
    main()
