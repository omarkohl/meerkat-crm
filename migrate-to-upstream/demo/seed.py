#!/usr/bin/env python3
"""Fill an empty fork instance with demo data through its API. Run: ./ctl seed

Deterministic apart from dates relative to today. All people are invented.
"""

import base64
import datetime as dt
import hmac
import io
import json
import os
import random
import struct
import time
import urllib.error
import urllib.request
import uuid
from http.cookiejar import CookieJar
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(os.environ.get("MEERKAT_DEMO") or Path.home() / "meerkat-demo")
BASE = f"http://127.0.0.1:{os.environ.get('FORK_PORT', '7300')}/api/v1"
UPSTREAM = f"http://127.0.0.1:{os.environ.get('UPSTREAM_PORT', '7301')}/api/v1"
DAV = f"http://127.0.0.1:{os.environ.get('FORK_DAV_PORT', '5232')}"
PASSWORD = "Demo-Meerkat-2027!"
R = random.Random(2027)
TODAY = dt.date.today()


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def call(self, method, path, body=None, files=None, missing_ok=False):
        headers, data = {}, None
        if files:
            boundary = uuid.uuid4().hex
            data = b""
            for field, (name, content, mime) in files.items():
                data += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
                         f"Content-Type: {mime}\r\n\r\n").encode() + content + b"\r\n"
            data += f"--{boundary}--\r\n".encode()
            headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        while True:
            try:
                with self.opener.open(urllib.request.Request(BASE + path, data, headers, method=method)) as r:
                    raw = r.read()
                    return json.loads(raw) if raw and "json" in r.headers.get("Content-Type", "") else raw
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(1.1)
                    continue
                if e.code == 404 and missing_ok:
                    return None
                raise RuntimeError(f"{method} {path}: {e.code} {e.read().decode()[:400]} body={body}") from e

    def register(self, username, email, language="en"):
        self.call("POST", "/register", {"username": username, "email": email, "password": PASSWORD, "language": language})
        self.call("POST", "/login", {"identifier": username, "password": PASSWORD})
        return self


# --- pictures ---------------------------------------------------------------

def _font(size):
    return ImageFont.load_default(size)


def _encode(img, fmt="JPEG"):
    buf = io.BytesIO()
    img.save(buf, fmt, quality=88)
    return buf.getvalue()


def _colour(light=False):
    base = 150 if light else 40
    return tuple(R.randint(base, base + 100) for _ in range(3))


def avatar(initials):
    """A drawn face with initials: clearly not a real person."""
    img = Image.new("RGB", (800, 800), _colour(light=True))
    d = ImageDraw.Draw(img)
    d.ellipse((230, 150, 570, 520), fill=_colour())
    d.ellipse((120, 500, 680, 1100), fill=_colour())
    for x in (320, 440):
        d.ellipse((x, 290, x + 40, 330), fill="white")
    d.arc((330, 330, 470, 440), 20, 160, fill="white", width=12)
    d.text((400, 700), initials, font=_font(110), fill="white", anchor="mm")
    return _encode(img)


def scene(caption):
    w, h = R.choice([(2400, 1600), (1600, 2400), (1920, 1080), (1200, 1200)])
    top, bottom = _colour(light=True), _colour()
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        d.line((0, y, w, y), fill=tuple(int(a + (b - a) * y / h) for a, b in zip(top, bottom)))
    sun = R.randint(w // 8, w * 7 // 8)
    d.ellipse((sun - 90, h // 6, sun + 90, h // 6 + 180), fill=(250, 220, 120))
    for _ in range(R.randint(2, 5)):
        x, peak = R.randint(-200, w), R.randint(h // 3, h * 2 // 3)
        d.polygon([(x - w // 3, h), (x, peak), (x + w // 3, h)], fill=_colour())
    d.text((w // 2, h - 100), caption, font=_font(72), fill="white", anchor="mm")
    return _encode(img)


# --- people -----------------------------------------------------------------

LOCALES = {
    "de": dict(
        female="Anna Lena Marie Sophie Katharina Julia Laura Hannah Lea Johanna Clara Theresa Miriam Franziska Birgit Sabine Ursula Jana Greta Paula".split(),
        male="Lukas Jonas Felix Paul Leon Maximilian Tobias Florian Stefan Andreas Matthias Jürgen Björn Sören Niklas Moritz Henrik Uwe Klaus Dieter".split(),
        last="Müller Schmidt Schneider Fischer Weber Meyer Wagner Becker Hoffmann Schäfer Koch Bauer Richter Klein Wolf Schröder Neumann Schwarz Zimmermann Braun Krüger Hofmann Hartmann Lange Werner Krause Lehmann Köhler Herrmann König".split(),
        cities=[("Berlin", "Berlin", "10115"), ("Hamburg", "Hamburg", "20095"), ("Freiburg", "Baden-Württemberg", "79098"), ("München", "Bayern", "80331"), ("Köln", "Nordrhein-Westfalen", "50667"), ("Leipzig", "Sachsen", "04109")],
        streets=["Hauptstraße", "Gartenweg", "Lindenallee", "Schulstraße", "Bahnhofstraße", "Am Mühlbach"], country="Germany", dial="+49 17"),
    "en": dict(
        female="Emma Olivia Charlotte Amelia Grace Chloe Lucy Megan Rachel Sarah Abigail Nora Ruby Hazel Iris".split(),
        male="James Oliver William Henry Jack Thomas Samuel Daniel Ethan Nathan Owen Caleb Isaac Liam Adrian".split(),
        last="Smith Johnson Brown Taylor Wilson Davies Evans Walker Wright Thompson Hughes Clarke Baker Turner Parker Bennett Murphy Kelly O'Brien McCarthy".split(),
        cities=[("London", "England", "N1 9GU"), ("Edinburgh", "Scotland", "EH1 1YZ"), ("Dublin", "Leinster", "D02 X285"), ("Toronto", "Ontario", "M5V 2T6"), ("Austin", "Texas", "78701")],
        streets=["High Street", "Maple Avenue", "Church Lane", "King Street", "Riverside Drive"], country="United Kingdom", dial="+44 79"),
    "it": dict(female="Giulia Francesca Chiara Elena Martina Sara".split(), male="Marco Luca Matteo Andrea Davide Niccolò".split(),
        last="Rossi Russo Ferrari Esposito Bianchi Romano Colombo Ricci Marino Greco".split(),
        cities=[("Milano", "Lombardia", "20121"), ("Bologna", "Emilia-Romagna", "40121"), ("Torino", "Piemonte", "10121")],
        streets=["Via Roma", "Via Garibaldi", "Corso Italia"], country="Italy", dial="+39 34"),
    "es": dict(female="Lucía María Carmen Paula Sofía Inés".split(), male="Alejandro Javier Pablo Sergio Iñaki Álvaro".split(),
        last="García Fernández González Rodríguez López Martínez Sánchez Pérez Muñoz Ibáñez".split(),
        cities=[("Madrid", "Madrid", "28001"), ("Valencia", "Valencia", "46001"), ("Sevilla", "Andalucía", "41001")],
        streets=["Calle Mayor", "Avenida de la Constitución", "Calle del Sol"], country="Spain", dial="+34 6"),
    "fr": dict(female="Camille Léa Manon Chloé Élodie Amélie".split(), male="Louis Hugo Théo Rémi Benoît Jérôme".split(),
        last="Martin Bernard Dubois Lefèvre Moreau Laurent Girard Roux Fontaine Mercier".split(),
        cities=[("Lyon", "Auvergne-Rhône-Alpes", "69001"), ("Nantes", "Pays de la Loire", "44000"), ("Strasbourg", "Grand Est", "67000")],
        streets=["Rue de la République", "Avenue Victor Hugo", "Place des Terreaux"], country="France", dial="+33 6"),
}
OTHER = [("Yuki", "田中", "female"), ("美咲", "佐藤", "female"), ("伟", "王", "male"), ("Дмитрий", "Иванов", "male"), ("Ольга", "Петрова", "female"),
         ("Νίκος", "Παπαδόπουλος", "male"), ("محمد", "العلي", "male"), ("נועה", "כהן", "female"), ("Priya", "Raghunathan", "female"),
         ("Arjun", "Mehta", "male"), ("Chiamaka", "Okafor", "female"), ("Kwame", "Mensah", "male"), ("Zsófia", "Őrsi", "female"),
         ("Łukasz", "Wiśniewski", "male"), ("Siân", "Gwynne-Ŵyr", "female"), ("Þóra", "Jónsdóttir", "female"), ("Nguyễn", "Thị Hà", "female"),
         ("Ayşe", "Yılmaz", "female"), ("Đorđe", "Šarić", "male"), ("Mónica", "Nuñez-Oyelaran", "female")]
COMPANIES = [("Stadtwerke Freiburg", ["IT", "Netze", "Kundenservice"]), ("Siemens", ["R&D", "Finance"]), ("Charité", ["Neurology", "Administration"]),
             ("Northwind Traders", ["Sales", "Logistics"]), ("Fabrikam", ["Engineering", "Design"]), ("Universität Leipzig", ["Informatik", "Philosophie"]),
             ("Contoso Health", ["Research"]), ("Bäckerei Sonnenschein", [""]), ("Studio Ahorn", ["Architecture"]), ("Deutsche Bahn", ["Planung"])]
JOBS = ["Software Engineer", "Teacher", "Nurse", "Product Manager", "Architect", "Researcher", "Lawyer", "Carpenter", "Designer",
        "Physiotherapist", "Data Analyst", "Journalist", "Lehrerin", "Projektleiter", "Midwife", "Chef", "Consultant"]
CIRCLES = ["Friends", "Family", "Work", "Former colleagues", "Neighbours", "Climbing club", "Choir", "Book club", "University", "School", "Parents' group", "Clients"]
MET = ["University flatmate", "Neighbour since we moved to Freiburg", "At Anna's wedding", "Choir rehearsal", "Conference in Lisbon 2019",
       "Through the climbing gym", "Same kindergarten parents' evening", "Worked in the same team for three years", "Auf der Fähre nach Helgoland", "Language course in Bologna"]
FOOD = ["Vegetarian", "Vegan", "Nut allergy!", "Loves spicy food", "Lactose intolerant", "No pork", "Isst alles außer Rosenkohl", "Coeliac — strictly gluten free"]
NOTES = [
    "Talked about the new job. Happy, but the commute is long.", "Recommended \"The Overstory\". Wants to borrow my copy.",
    "Planning a trip to Japan in spring. Ask how it went.", "Moved to a bigger flat; housewarming in autumn.",
    "Knee injury, no running for a few months.", "Birthday gift idea: good coffee beans.", "Asked for feedback on a side project.",
    "Hat angefangen, Cello zu lernen. Übt jeden Abend.", "Kinder heißen Mia und Ben. Mia kommt im Sommer in die Schule.",
    "Wir haben über den Garten gesprochen – bringt mir Tomatensetzlinge mit.", "Sucht eine neue Wohnung, gern in unserer Nähe.",
    "Ha cambiado de trabajo y ahora vive cerca del río.", "Ci siamo visti a Bologna, mangiato benissimo.", "On a parlé de son déménagement à Nantes.",
    "Lent them the drill. 🔧 Get it back!", "Prefers calls over messages. Best after 19:00.",
]
LONG_NOTE = ("Long conversation over dinner.\n\n" + "\n".join(f"- point {i}: {n}" for i, n in enumerate(NOTES, 1))
             + "\n\nFollow up in a month. Quotes \"like this\", commas, semicolons; backslash \\ and <tags> & ampersands.")
ACTIVITIES = [("Dinner", "Trattoria da Enzo", "Great pasta, long talk"), ("Wanderung", "Schauinsland", "Acht Stunden, Muskelkater am nächsten Tag"),
              ("Coffee", "Café am Bahnhof", "Quick catch-up"), ("Board game night", "Our place", "They won every round"), ("Phone call", "", "An hour about the move"),
              ("Concert", "Konzerthaus", "Row 4, wonderful cellist"), ("Birthday party", "Their garden", "Brought the cake"), ("Climbing", "Boulderhalle Blockhaus", "Finally did the blue overhang"),
              ("Choir concert", "St. Martin", "Full church"), ("Lunch", "Canteen", "Talked shop"), ("Museum", "Augustinermuseum", ""), ("Movie night", "Kino Harmonie", "Disagreed about the ending")]
TRIPS = ["Weekend at Lake Constance", "Hiking week in the Dolomites", "Conference in Lisbon", "Skiing in Vorarlberg", "Family reunion", "Road trip through Brittany"]
REMINDERS = [("Call and ask how the move went", "once"), ("Send birthday card", "yearly"), ("Check in", "monthly"), ("Coffee catch-up", "quarterly"),
             ("Ask about the project", "weekly"), ("Plan the summer trip", "six-months"), ("Return the borrowed book", "once"), ("Anrufen!", "monthly")]


def date(days):
    return (TODAY - dt.timedelta(days=days)).isoformat()


def stamp(days, hour=None):
    return f"{date(days)}T{hour if hour is not None else R.randint(8, 21):02d}:{R.choice([0, 15, 30, 45]):02d}:00Z"


def birthday(low=2, high=88):
    y, m, d = TODAY.year - R.randint(low, high), R.randint(1, 12), R.randint(1, 28)
    return f"--{m:02d}-{d:02d}" if R.random() < 0.15 else f"{y}-{m:02d}-{d:02d}"


def slug(s):
    table = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "é": "e", "è": "e", "í": "i", "á": "a", "ñ": "n", "ó": "o", "'": "", " ": "-"})
    out = s.lower().translate(table)
    return out if out.isascii() else "user" + str(abs(hash_(s)) % 10000)


def hash_(s):
    return sum(ord(c) * 31 ** i for i, c in enumerate(s)) % (2 ** 31)


def person(locale, last=None, gender=None, used=set()):
    L = LOCALES[locale]
    gender = gender or R.choice(["female", "male"])
    for _ in range(200):
        first, family = R.choice(L[gender]), last or R.choice(L["last"])
        if (first, family) not in used:
            break
    used.add((first, family))
    c = {"firstname": first, "lastname": family, "gender": gender}
    city, region, postal = R.choice(L["cities"])
    mail = f"{slug(first)}.{slug(family)}"
    if R.random() < 0.8:
        c["emails"] = [{"type": "home", "value": f"{mail}@example.{R.choice(['com', 'org', 'net'])}"}]
        if R.random() < 0.2:
            c["emails"].append({"type": "work", "value": f"{mail}@work.example"})
    if R.random() < 0.75:
        c["phones"] = [{"type": "mobile", "value": f"{L['dial']}{R.randint(0, 9)} {R.randint(1000000, 9999999)}"}]
        if R.random() < 0.15:
            c["phones"].append({"type": R.choice(["home", "work"]), "value": f"{L['dial'][:3]} 761 {R.randint(100000, 999999)}"})
    if R.random() < 0.65:
        c["birthday"] = birthday(18, 85)
    if R.random() < 0.45:
        c["addresses"] = [{"type": "home", "street": f"{R.choice(L['streets'])} {R.randint(1, 120)}", "city": city, "region": region, "postal": postal, "country": L["country"]}]
    if R.random() < 0.4:
        company, departments = R.choice(COMPANIES)
        c.update(organization=company, department=R.choice(departments), job_title=R.choice(JOBS))
        if R.random() < 0.15:
            c["role"] = R.choice(["Mentor", "Team lead", "Betriebsrat", "Treasurer"])
    if R.random() < 0.08:
        c["nickname"] = first[:3]
    if R.random() < 0.03:
        c.update(prefix="Dr.", suffix="PhD", middle_name=R.choice(["Amara", "Maria", "James", "von und zu"]))
    if R.random() < 0.25:
        c["food_preference"] = R.choice(FOOD)
    if R.random() < 0.35:
        c["how_we_met"] = R.choice(MET)
    if R.random() < 0.06:
        c["urls"] = [{"type": "website", "value": f"https://{mail}.example.org"}]
    if R.random() < 0.05:
        c["impps"] = [{"type": R.choice(["signal", "matrix", "skype"]), "value": f"@{mail}:example.org"}]
    if R.random() < 0.12:
        c["custom_fields"] = {R.choice(["T-shirt size", "Favourite band", "Allergies"]): R.choice(["M", "L", "Radiohead", "Die Ärzte", "Pollen, cats"])}
    if R.random() < 0.12:
        c["note"] = R.choice(NOTES)
    return c


def population(count):
    """Households first, so that families share names and addresses, then individuals."""
    people, relations = [], []
    weights = dict(de=52, en=28, it=7, es=6, fr=7)
    locale = lambda: R.choices(list(weights), list(weights.values()))[0]
    for _ in range(55):
        loc = locale()
        family = R.choice(LOCALES[loc]["last"])
        a, b = person(loc, family, "female"), person(loc, family, "male")
        address = a.get("addresses") or b.get("addresses")
        group = [a, b] + [person(loc, family) for _ in range(R.choice([0, 1, 1, 2, 3]))]
        start = len(people)
        circle = R.choice(["Family", "Friends", "Neighbours", "Parents' group"])
        for i, m in enumerate(group):
            m["circles"] = [circle]
            if address:
                m["addresses"] = address
            if i >= 2:
                for key in ("organization", "department", "job_title", "role", "prefix", "suffix", "middle_name"):
                    m.pop(key, None)
                m["birthday"] = birthday(2, 17)
        anniversary = f"{R.randint(1995, 2022)}-{R.randint(1, 12):02d}-{R.randint(1, 28):02d}"
        a["anniversary"] = b["anniversary"] = anniversary
        people += group
        relations += [(start, start + 1, "Spouse"), (start + 1, start, "Spouse")]
        for i in range(2, len(group)):
            relations += [(start, start + i, "Child"), (start + i, start, "Parent"), (start + i, start + 1, "Parent")]
        if len(group) > 3:
            relations.append((start + 2, start + 3, "Sibling"))
    for first, family, gender in OTHER:
        people.append({"firstname": first, "lastname": family, "gender": gender, "circles": [R.choice(CIRCLES)], "birthday": birthday(20, 70),
                       "emails": [{"type": "home", "value": f"user{len(people)}@example.com"}]})
    while len(people) < count:
        c = person(locale())
        c["circles"] = R.sample(CIRCLES, R.choices([0, 1, 2, 3], [20, 55, 20, 5])[0])
        if R.random() < 0.04:  # known by first name only
            c.pop("lastname")
        people.append(c)
    return people, relations


# --- seeding ----------------------------------------------------------------

def upload(client, data, name="p.jpg"):
    return client.call("POST", "/images", files={"file": (name, data, "image/jpeg")})["id"]


def log(text):
    print(f"{dt.datetime.now():%H:%M:%S} {text}", flush=True)


def seed_contacts(api, count, pictures):
    people, relations = population(count)
    ids = []
    for c in people:
        ids.append(api.call("POST", "/contacts", c)["contact"]["ID"])
    log(f"{len(ids)} contacts")
    for a, b, kind in relations:
        other = people[b]
        api.call("POST", f"/contacts/{ids[a]}/relationships", {"name": f"{other['firstname']} {other.get('lastname', '')}".strip(), "type": kind, "related_contact_id": ids[b]})
    for i in R.sample(range(len(people)), count // 12):
        a = ids[i]
        if R.random() < 0.6:
            j = R.randrange(len(people))
            if j != i:
                api.call("POST", f"/contacts/{a}/relationships", {"name": people[j]["firstname"], "type": R.choice(["Friend", "Colleague", "Neighbor", "Best Friend", "Partner", "Manager"]), "related_contact_id": ids[j]})
        else:
            api.call("POST", f"/contacts/{a}/relationships", {"name": R.choice(["Oma Hilde", "Old flatmate Jo", "Baby Emil", "Rex (dog)"]), "type": R.choice(["Parent", "Friend", "Child"]), "birthday": birthday(1, 80)})
    log("relationships")
    with_photo = R.sample(range(len(people)), int(count * pictures))
    for i in with_photo:
        p = people[i]
        api.call("POST", f"/contacts/{ids[i]}/profile_picture", files={"photo": ("a.jpg", avatar(p["firstname"][:1] + p.get("lastname", " ")[:1]), "image/jpeg")})
    log(f"{len(with_photo)} profile pictures")
    return people, ids, with_photo


def seed_history(api, people, ids, notes, activities, reminders):
    circle_members = {}
    for i, p in enumerate(people):
        for circle in p.get("circles", []):
            circle_members.setdefault(circle, []).append(i)
    active = R.sample(range(len(ids)), len(ids) // 3)
    note_ids = []
    for n in range(notes):
        i = R.choice(active)
        content = LONG_NOTE if n % 97 == 5 else " ".join(R.sample(NOTES, R.choices([1, 2, 3], [70, 22, 8])[0]))
        note_ids.append(api.call("POST", f"/contacts/{ids[i]}/notes", {"content": content, "date": stamp(R.randint(0, 1400))})["note"]["ID"])
    for n in range(15):
        api.call("POST", "/notes", {"content": f"Idea {n + 1}: {R.choice(NOTES)}", "date": stamp(R.randint(0, 200))})
    log(f"{notes} notes")
    activity_ids = []
    circles = [m for m in circle_members.values() if len(m) > 3]
    for n in range(activities):
        group = R.choice(circles)
        members = [ids[i] for i in R.sample(group, min(len(group), R.choices([1, 2, 3, 6], [45, 30, 15, 10])[0]))]
        days = R.randint(0, 1200)
        body = {"contact_ids": members, "date": stamp(days)}
        if n % 12 == 0:
            body.update(title=R.choice(TRIPS), location=R.choice(["Bodensee", "Dolomiten", "Lisboa", "Bretagne"]), description="Several days away together.",
                        date=f"{date(days)}T00:00:00Z", end_date=f"{date(days - R.randint(1, 6))}T00:00:00Z")
        else:
            title, location, description = R.choice(ACTIVITIES)
            body.update(title=title, location=location, description=description)
        activity_ids.append(api.call("POST", "/activities", body)["activity"]["ID"])
    log(f"{activities} activities")
    for n in range(reminders):
        i = R.choice(active)
        message, recurrence = R.choice(REMINDERS)
        r = api.call("POST", f"/contacts/{ids[i]}/reminders", {"message": message, "recurrence": recurrence, "contact_id": ids[i],
                     "remind_at": stamp(-R.randint(-20, 200), 9), "by_mail": R.random() < 0.25, "reoccur_from_completion": R.random() < 0.3})
        if n % 6 == 0:
            api.call("POST", f"/reminders/{r['reminder']['ID']}/complete")
    log(f"{reminders} reminders")
    return note_ids, activity_ids


def seed_images(api, people, ids, with_photo, note_ids, activity_ids, scale):
    total = 0

    def pictures(n, caption):
        nonlocal total
        total += n
        return [upload(api, scene(f"{caption} {k + 1}")) for k in range(n)]

    for k, note_id in enumerate(R.sample(note_ids, int(45 * scale))):
        note = api.call("GET", f"/notes/{note_id}")
        note = note.get("note", note)
        n = 20 if k == 0 else R.choices([1, 2, 3, 5], [55, 25, 14, 6])[0]
        api.call("PUT", f"/notes/{note_id}", {"content": note["content"], "date": note["date"], "contact_id": note["contact_id"], "image_ids": pictures(n, f"Note {note_id}")})
    for k in range(int(8 * scale)):  # a picture and no text
        api.call("POST", f"/contacts/{ids[R.choice(with_photo)]}/notes", {"content": "", "date": stamp(R.randint(0, 600)), "image_ids": pictures(R.choice([1, 2]), "Photo only")})
    log("note images")
    for k, activity_id in enumerate(R.sample(activity_ids, int(35 * scale))):
        a = api.call("GET", f"/activities/{activity_id}")
        a = a.get("activity", a)
        n = 14 if k == 0 else R.choices([1, 2, 4, 6], [40, 30, 20, 10])[0]
        body = {key: a[key] for key in ("title", "description", "location", "date") if key in a}
        body.update(contact_ids=[c["ID"] for c in a["contacts"] or []], image_ids=pictures(n, a["title"]))
        if a.get("end_date"):
            body["end_date"] = a["end_date"]
        api.call("PUT", f"/activities/{activity_id}", body)
    log("activity images")
    for k, i in enumerate(R.sample(with_photo, int(30 * scale))):
        current = api.call("GET", f"/contacts/{ids[i]}")
        current = current.get("contact", current)
        have = [img["id"] for img in current.get("images") or []]
        new = pictures(45 if k == 0 else R.randint(1, 5), people[i]["firstname"])
        api.call("PUT", f"/contacts/{ids[i]}/images", {"image_ids": have + new})
        if k % 3 == 0:  # profile picture cut from a gallery photo
            api.call("PUT", f"/contacts/{ids[i]}/main_image", {"image_id": new[0], "crop": {"x": 100, "y": 100, "size": 700}})
    log(f"gallery images; {total} pictures besides the avatars")


def totp(secret):
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    mac = hmac.digest(key, struct.pack(">Q", int(time.time()) // 30), "sha1")
    o = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[o:o + 4])[0] & 0x7fffffff) % 10 ** 6:06d}"


def vcard_import(api):
    """An import with photos and properties Meerkat has no field for (they must survive)."""
    cards = []
    for k in range(25):
        p = person(R.choice(["de", "en"]))
        name = f"{p['firstname']} {p['lastname']}"
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"UID:imported-{k:03d}", f"FN:{name}", f"N:{p['lastname']};{p['firstname']};;;",
                 f"EMAIL;TYPE=HOME:import{k}@example.com", f"X-SOCIALPROFILE;TYPE=linkedin:https://www.linkedin.com/in/import-{k}",
                 "X-PHONETIC-FIRST-NAME:Fonetik", f"item1.TEL:+49 30 55500{k:02d}", "item1.X-ABLABEL:Boat", "CATEGORIES:Imported,Friends",
                 "NOTE:Imported from the old phone.\\nSecond line\\, with a comma."]
        if k % 3 == 0:
            lines.append("PHOTO;ENCODING=b;TYPE=JPEG:" + base64.b64encode(avatar(p["firstname"][0] + p["lastname"][0])).decode())
        cards.append("\r\n".join(lines + ["END:VCARD"]))
    up = api.call("POST", "/contacts/import/vcf/upload", files={"file": ("old-phone.vcf", "\r\n".join(cards).encode(), "text/vcard")})
    done = api.call("POST", "/contacts/import/vcf/confirm", {"session_id": up["session_id"], "actions": [{"row_index": r["row_index"], "action": "add"} for r in up["rows"]]})
    log(f"vCard import: {done['created']} created, {done['skipped']} skipped")


def calendar_file(people):
    events = []
    with_mail = [p for p in people if p.get("emails")]
    for k, p in enumerate(R.sample(with_mail, 30)):
        day = (TODAY - dt.timedelta(days=R.randint(-30, 300))).strftime("%Y%m%d")
        events.append(f"BEGIN:VEVENT\r\nUID:cal-{k}@example.test\r\nDTSTAMP:{day}T080000Z\r\nDTSTART:{day}T180000Z\r\nDTEND:{day}T193000Z\r\n"
                      f"SUMMARY:Calendar: meet {p['firstname']}\r\nLOCATION:Office\r\nATTENDEE;CN={p['firstname']}:mailto:{p['emails'][0]['value']}\r\nEND:VEVENT")
    body = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//demo//EN\r\n" + "\r\n".join(events) + "\r\nEND:VCALENDAR\r\n"
    (ROOT / "fork/sink/calendar.ics").write_text(body, newline="")


def dav(method, path, body=b""):
    auth = "Basic " + base64.b64encode(b"testuser:testpass").decode()
    req = urllib.request.Request(DAV + path, body, {"Authorization": auth, "Content-Type": "text/xml"}, method=method)
    with urllib.request.urlopen(req) as r:
        return r.read()


def integrations(api, people):
    secrets = {}
    for name in ("Phone (DAVx5)", "Home script", "Old laptop"):
        secrets[name] = api.call("POST", "/api-tokens", {"name": name})
    api.call("DELETE", f"/api-tokens/{secrets['Old laptop']['id']}")
    secrets["ics"] = api.call("POST", "/ics-feed")["token"]
    events = ["contact.created", "contact.updated", "contact.deleted", "contact.restored", "note.created", "activity.created"]
    api.call("POST", "/webhooks", {"name": "Home automation", "url": "http://sink:8000/hook", "events": events, "is_active": True})
    api.call("POST", "/webhooks", {"name": "Disabled one", "url": "http://sink:8000/old", "events": events[:1], "is_active": False})
    calendar_file(people)
    calendar = api.call("POST", "/calendars", {"name": "Private calendar", "url": "http://sink:8000/calendar.ics", "username": "cal", "password": "cal-secret", "sync_enabled": True, "past_days": 365, "future_days": 90})
    api.call("POST", f"/calendars/{calendar['id']}/sync")
    dav("MKCOL", "/testuser/contacts/", b'<?xml version="1.0"?><mkcol xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:carddav"><set><prop>'
        b"<resourcetype><collection/><C:addressbook/></resourcetype><displayname>Contacts</displayname></prop></set></mkcol>")
    api.call("PUT", "/carddav/connection", {"base_url": "http://radicale:5232", "address_book_path": "/testuser/contacts/", "address_book_name": "Contacts",
                                             "username": "testuser", "password": "testpass", "direction": "two_way", "sync_enabled": True})
    return secrets


def sync_carddav(api):
    api.call("POST", "/carddav/connection/sync")
    while True:
        time.sleep(3)
        c = api.call("GET", "/carddav/connection")
        c = c.get("connection", c)
        if not c.get("sync_running"):
            log(f"CardDAV sync: {c.get('last_sync_status')} {c.get('last_sync_error', '')} {c.get('last_sync_stats')}")
            return


def extras(api):
    """Contacts that arrive from the CardDAV server."""
    for k, (first, last) in enumerate([("Henrike", "Vogt"), ("Tomasz", "Zając"), ("Isabel", "Moreno")]):
        card = ("BEGIN:VCARD\r\nVERSION:3.0\r\n" f"UID:from-server-{k}\r\nFN:{first} {last}\r\nN:{last};{first};;;\r\n"
                f"TEL;TYPE=CELL:+49 151 2000{k}00\r\nX-SOCIALPROFILE;TYPE=github:https://github.com/example-{k}\r\nORG:Verein Nord\r\n"
                "BDAY:1984-02-1" f"{k}\r\nNOTE:Added on the phone.\r\nEND:VCARD\r\n")
        dav("PUT", f"/testuser/contacts/from-server-{k}.vcf", card.encode())
    sync_carddav(api)


def custom_field_choice(api):
    api.call("PATCH", "/users/enabled-contact-fields", {"fields": ["emails", "phones", "addresses", "birthday", "organization", "job_title", "note"]})


def main():
    demo = Client().register("demo", "demo@example.test")
    demo.call("PATCH", "/users/custom-fields", {"names": ["T-shirt size", "Favourite band", "Allergies"]})
    people, ids, with_photo = seed_contacts(demo, 900, 0.28)
    note_ids, activity_ids = seed_history(demo, people, ids, notes=700, activities=170, reminders=140)
    seed_images(demo, people, ids, with_photo, note_ids, activity_ids, scale=1)
    vcard_import(demo)
    secrets = integrations(demo, people)

    # Deleted things: trash, purged from trash, archived, deleted notes and activities.
    victims = R.sample(ids, 22)
    for i in victims[:12] + victims[12:16]:
        demo.call("DELETE", f"/contacts/{i}")
    for i in victims[12:16]:
        demo.call("DELETE", f"/trash/contacts/{i}")
    for i in victims[16:]:
        demo.call("POST", f"/contacts/{i}/archive")
    for i in R.sample(note_ids, 10):
        demo.call("DELETE", f"/notes/{i}", missing_ok=True)  # gone with its contact
    for i in R.sample(activity_ids, 6):
        demo.call("DELETE", f"/activities/{i}", missing_ok=True)
    log("trash, archive, deletions")
    sync_carddav(demo)
    extras(demo)

    # Second user, German, with two-factor login.
    ben = Client().register("ben", "ben@example.test", "de")
    ben.call("PATCH", "/users/date-format", {"date_format": "iso"})
    people2, ids2, photo2 = seed_contacts(ben, 190, 0.15)
    notes2, activities2 = seed_history(ben, people2, ids2, notes=80, activities=25, reminders=20)
    seed_images(ben, people2, ids2, photo2, notes2, activities2, scale=0.2)
    secrets["ben_token"] = ben.call("POST", "/api-tokens", {"name": "ben phone"})
    secrets["ben_ics"] = ben.call("POST", "/ics-feed")["token"]
    custom_field_choice(ben)
    setup = ben.call("POST", "/users/me/2fa/setup", {"password": PASSWORD})
    codes = ben.call("POST", "/users/me/2fa/enable", {"password": PASSWORD, "code": totp(setup["secret"])})
    secrets["ben_totp_secret"] = setup["secret"]
    secrets["ben_recovery_codes"] = codes["recovery_codes"]

    path = ROOT / "fork/secrets.json"
    path.write_text(json.dumps(secrets, indent=1))
    path.chmod(0o600)
    log("done")


if __name__ == "__main__":
    main()
