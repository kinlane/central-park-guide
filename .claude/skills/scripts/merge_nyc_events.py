"""
Merge latest NYC Open Data events into the central-park-guide _events/ directory.

- Cleans up event titles (removes LLC/DBA suffixes, normalizes case)
- Maps event types to site categories (sports, runs-races, etc.)
- Matches locations against the places vocabulary
- Adds new events; updates existing events with refreshed data
- Never deletes Conservancy (cpc-) or centralpark.com (cpcom-) events

Usage:
  1. Fetch latest events from NYC Open Data API to /tmp/central_park_events_latest.json:
       Loop offset = 0, 1000, 2000... until <1000 returned. Combine into JSON array.
       API: https://data.cityofnewyork.us/resource/tvpp-9vvx.json
       Filter: event_location like 'Central Park%'
  2. Run: python3 .claude/skills/scripts/merge_nyc_events.py
"""

import json
import yaml
import os
import re
import sys
from datetime import datetime, timedelta, time as dtime
from collections import defaultdict
from html import unescape

# Resolve paths relative to script location (../../.. is the repo root)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.normpath(os.path.join(SCRIPT_DIR, '..', '..', '..'))

LATEST_JSON = '/tmp/central_park_events_latest.json'
PLACES_PATH = os.path.join(REPO_ROOT, '_data', 'central-park-places.yml')
EVENTS_DIR = os.path.join(REPO_ROOT, '_events')
NYRR_JSON_PATH = os.path.join(REPO_ROOT, '_data', 'nyrr-races.json')
CHARITY_WALKS_PATH = os.path.join(REPO_ROOT, '_data', 'charity-walks.yml')
NYCC_CACHE_PATH = os.path.join(REPO_ROOT, '_data', 'nycc-rides.json')
NYCPARKS_CACHE_PATH = os.path.join(REPO_ROOT, '_data', 'nycparks-events.json')
SUMMERSTAGE_CACHE_PATH = os.path.join(REPO_ROOT, '_data', 'summerstage-events.json')
NAUMBURG_CACHE_PATH = os.path.join(REPO_ROOT, '_data', 'naumburg-events.json')
CONSERVANCY_CACHE_PATH = os.path.join(REPO_ROOT, '_data', 'central-park-conservancy-events.json')
CENTRALPARK_COM_CACHE_PATH = os.path.join(REPO_ROOT, '_data', 'centralpark-com-events.json')
PUBLICTHEATER_SEASONS_PATH = os.path.join(REPO_ROOT, '_data', 'publictheater-seasons.yml')
BIRDING_WALKS_PATH = os.path.join(REPO_ROOT, '_data', 'birding-walks.yml')

BOROUGHS = ['Manhattan', 'Brooklyn', 'Queens', 'Bronx', 'Staten Island']

# ── Load places vocabulary ────────────────────────────────────────────
with open(PLACES_PATH) as f:
    places_data = yaml.safe_load(f)

place_lookup = {}
for category, items in places_data.items():
    if not isinstance(items, list):
        continue
    for item in items:
        key = item['name'].lower()
        entry = {'name': item['name'], 'category': category}
        place_lookup[key] = entry
        for alt in item.get('alternate_names', []):
            place_lookup[alt.lower()] = entry

search_tokens = sorted(place_lookup.keys(), key=len, reverse=True)


def match_places(location):
    """Return all distinct vocabulary places mentioned in the location string,
    ordered by their position in the source. Greedy longest-first to avoid
    shorter tokens overlapping a longer match."""
    loc = list(location.lower())
    matches = []  # (index, name, category)
    seen = set()
    for token in search_tokens:  # longest-first
        text = ''.join(loc)
        idx = text.find(token)
        if idx < 0:
            continue
        entry = place_lookup[token]
        if entry['name'] not in seen:
            matches.append((idx, entry['name'], entry['category']))
            seen.add(entry['name'])
        # Mask the matched span so shorter tokens can't overlap-claim it
        for i in range(idx, idx + len(token)):
            loc[i] = ' '
    matches.sort(key=lambda m: m[0])
    return [{'name': n, 'category': c} for _, n, c in matches]


def match_place(location):
    """Back-compat: first matched place, or None."""
    matches = match_places(location)
    return matches[0] if matches else None


# ── NYRR enrichment ────────────────────────────────────────────────────
def load_nyrr_cache():
    if not os.path.exists(NYRR_JSON_PATH):
        return {}
    with open(NYRR_JSON_PATH) as f:
        data = json.load(f)
    return data.get('races', {}) if isinstance(data, dict) else {}


nyrr_cache = load_nyrr_cache()


def derive_nyrr_slug(title):
    """NYRR slugs strip everything but lowercase alphanumerics; year prefix removed."""
    t = re.sub(r'^\s*20\d\d\s+', '', title or '')
    return re.sub(r'[^A-Za-z0-9]', '', t).lower()


def find_nyrr_record(title, year):
    """Look up a NYRR record by ({year}{slug}, then {slug} alone). Returns dict or None."""
    slug = derive_nyrr_slug(title)
    if not slug:
        return None
    candidates = [f'{year}{slug}'] if year else []
    candidates.append(slug)
    # Also try previous-year cache as a fallback for recurring annual races
    if year:
        candidates.append(f'{year - 1}{slug}')
    for k in candidates:
        rec = nyrr_cache.get(k)
        if rec and rec.get('parsed'):
            return rec
    return None


def enrich_places_from_nyrr(rec):
    """Tokenize NYRR description + course text against the places vocabulary.
    Returns ([{name,category}, ...], [borough, ...])."""
    blob = ' '.join(
        v for k, v in rec.items()
        if isinstance(v, str) and k in ('description', 'course_text', 'location')
    )
    landmarks = match_places(blob) if blob else []
    boroughs = []
    for b in (rec.get('boroughs') or []):
        if b in BOROUGHS and b not in boroughs:
            boroughs.append(b)
    # Also catch boroughs by direct text scan (in case rec.boroughs missed them)
    for b in BOROUGHS:
        if b not in boroughs and re.search(r'\b' + re.escape(b) + r'\b', blob, re.I):
            boroughs.append(b)
    return landmarks, boroughs


# ── Title cleanup ──────────────────────────────────────────────────────
KEEP_UPPER = {'NYC', 'NYRR', 'CP', 'CPW', 'CPE', 'CPN', 'CPS', 'LLC', 'DBA',
              'USA', 'EU', '4D', '5K', '10K', '15K', 'AME', 'DJ', 'LGBTQ',
              'NPR', 'PR', 'SSS', 'CPR', 'YMCA', 'NYU', 'CUNY', 'AIDS', 'IRC',
              'MGP', 'GSB', 'HS', 'MSA', 'CPC', 'TGI'}

def smart_title_case(text):
    """Title case but preserve known acronyms and short connecting words."""
    text = text.strip()
    if not text:
        return text
    # Lowercase connecting words
    small_words = {'a', 'an', 'and', 'as', 'at', 'but', 'by', 'for', 'in',
                   'of', 'on', 'or', 'the', 'to', 'with', 'vs'}
    words = text.split()
    result = []
    for i, w in enumerate(words):
        clean = re.sub(r'[^\w]', '', w)
        # Get just the leading alphabetic part (handles "CPW96")
        alpha_prefix_match = re.match(r'^([A-Za-z]+)', clean)
        alpha_prefix = alpha_prefix_match.group(1).upper() if alpha_prefix_match else ''

        if clean.upper() in KEEP_UPPER:
            result.append(re.sub(r'\w+', clean.upper(), w))
        elif alpha_prefix in KEEP_UPPER and len(alpha_prefix) >= 2 and alpha_prefix != clean.upper():
            # E.g. "CPW96" -> alpha "CPW" is in KEEP_UPPER, so uppercase the whole word
            result.append(w.upper())
        elif i > 0 and clean.lower() in small_words:
            result.append(w.lower())
        else:
            if w and w[0].isalpha():
                result.append(w[0].upper() + w[1:].lower())
            else:
                result.append(w)
    return ' '.join(result)


def clean_title(name):
    """Clean up an event title from raw NYC data."""
    title = name.strip()

    # All-numeric titles (e.g. "500247") are permit/order numbers, not event names.
    # These almost always correspond to private bookings at scenic spots (Ladies'
    # Pavilion, Cherry Hill, Cop Cot, Wagner Cove) where the permittee left the
    # "event name" field blank and the system substituted a reference number.
    # Substitute a meaningful title and let categorize() route them to private-events.
    if re.fullmatch(r'\d+', title):
        return 'Private Booking'

    # Strip "DBA Xxx" first (often comes after LLC) -- "...LLC, DBA SocRoc" -> "...LLC"
    title = re.sub(r',?\s+DBA\s+.*$', '', title, flags=re.IGNORECASE)

    # Now strip ", LLC" / " LLC" suffixes (run twice in case of nested commas)
    for _ in range(2):
        title = re.sub(r',?\s+LLC\.?\s*$', '', title, flags=re.IGNORECASE)
        title = re.sub(r',?\s+Inc\.?\s*$', '', title, flags=re.IGNORECASE)
        title = re.sub(r',?\s+Corp\.?\s*$', '', title, flags=re.IGNORECASE)

    # Strip generic season-year codes like "Spring26 April" -> "Spring April"
    title = re.sub(r'\b(Spring|Summer|Fall|Winter)\d+\b', r'\1', title, flags=re.IGNORECASE)

    # Add space inside CamelCase like "CPSports" -> "CP Sports"
    title = re.sub(r'([A-Z]{2,})([A-Z][a-z])', r'\1 \2', title)

    # Strip leading/trailing punctuation residue
    title = re.sub(r'^[,\s\-]+|[,\s\-]+$', '', title)

    # Title case
    title = smart_title_case(title)

    # Collapse multiple spaces
    title = re.sub(r'\s+', ' ', title)

    return title


# ── Categorization ─────────────────────────────────────────────────────
SPORT_KEYWORDS = ['softball', 'baseball', 'kickball', 'soccer', 'tennis',
                  't-ball', 't ball', 'pickleball', 'volleyball', 'basketball',
                  'lacrosse', 'rugby', 'cricket', 'frisbee', 'ultimate',
                  'football', 'flag football']

# Venues where a private booking is the DOMINANT use, derived from the corpus
# rather than guessed: each of these runs >=65% private-tagged events (Ladies'
# Pavilion 101/101, Cop Cot 88/90, Dene Lawn 41/42, Wagner Cove 34/35, Bow
# Bridge 9/9, Gapstow 7/7...). Deliberately EXCLUDES the big mixed-use spaces —
# Great Lawn (10% private), Heckscher Fields (3%), Levin Playground (9%) —
# where a pair of names in a title is far more likely to be a public program.
CEREMONY_PLACES = {
    "Ladies' Pavilion", 'Cop Cot', 'Dene Lawn', 'Wagner Cove', 'Belvedere Castle',
    'Shakespeare Garden', 'Mineral Springs', 'Cherry Hill', 'Bow Bridge',
    'Ross Pinetum', 'The Pool', 'Cedar Hill', 'Gapstow Bridge', 'Summit Rock',
    'The Pond', 'Great Hill',
}

# "Kushal and Taniah", "Matthew and Vanessa" — a bare pair of personal names with
# no event noun. Permittees leave the event-name field as just the couple, so the
# permit carries no wedding/ceremony word for private_signals to match and
# categorize() used to hand it the family-community catch-all. Two named private
# citizens then reached the family digest (caught 2026-08-30 pre-send).
#
# The shape alone is NOT enough — "Chess Lecture and Simul Series" matches it too
# — so it only counts at a CEREMONY_PLACES venue. Across 1,587 events the shape
# hits 5 titles, and that venue gate is exactly what separates the chess series
# from the four ceremonies.
PERSONAL_NAME_PAIR_RE = re.compile(
    r"[A-Z][a-z\u00e0-\u00ff'\u2019\-]+(?:\s[A-Z][a-z\u00e0-\u00ff'\u2019\-]+)?"
    r"\s(?:and|&|\+)\s"
    r"[A-Z][a-z\u00e0-\u00ff'\u2019\-]+(?:\s[A-Z][a-z\u00e0-\u00ff'\u2019\-]+)?"
)


def looks_like_private_ceremony(name, places):
    """True when a bare pair of personal names is booked at a ceremony venue."""
    if not places:
        return False
    if not PERSONAL_NAME_PAIR_RE.fullmatch(name.strip()):
        return False
    return any(p.get('name') in CEREMONY_PLACES for p in places)


def categorize(name, event_type, places=None):
    name_lower = name.lower()
    name_stripped = name_lower.strip()

    # Maintenance: explicit upkeep events
    if 'maintenance' in name_lower:
        return 'maintenance'

    # Closures: lawn/meadow closures
    if 'lawn closure' in name_lower or 'meadow closure' in name_lower:
        return 'closures'

    # Runs / races / walks (BEFORE sports/concerts so "Band of Parents 4 Mile Run Walk"
    # doesn't fall into concerts-performances on "band")
    #
    # `mile` is singular on purpose: it catches races named only by a mile
    # distance ("New Balance Fifth Avenue Mile"), which otherwise fell through to
    # the family-community catch-all and went invisible to every runner/cyclist/
    # walker tag-include. `\bmiles\b` is deliberately NOT matched — it would
    # over-tag a name like "Miles Davis" at a concert venue.
    if re.search(r'\b(walk|run|race|5k|10k|15k|half|marathon|jog|mile)\b', name_lower):
        # but skip if it's actually a training/lesson/class
        if not any(w in name_lower for w in ['training', 'lesson', 'class ', 'course']):
            return 'runs-races'

    # Education: school programs, training, mini-camps
    edu_signals = ['sss cpe', 'sss cpw', 'mini-camp', 'mini camp',
                   'soc-roc', 'socroc', 'soccer training', 'sports training',
                   'training', 'tutorial']
    if any(s in name_lower for s in edu_signals):
        return 'education'

    # Private events: ceremonies, parties, picnics, weddings
    private_signals = ['celebration', 'wedding', 'elopement', 'ceremony',
                       'birthday', 'micro wedding', 'baptism', 'memorial',
                       'bar mitzvah', 'bat mitzvah', 'reception',
                       'private booking', 'proposal']
    if any(s in name_lower for s in private_signals):
        return 'private-events'
    if name_stripped in ('party', 'picnic', 'miscellaneous'):
        return 'private-events'
    # A bare pair of names at a ceremony venue, with no word above to match on.
    if looks_like_private_ceremony(name, places):
        return 'private-events'

    # Sports: leagues (event_type) or sport keywords
    if event_type in ('Sport - Adult', 'Sport - Youth'):
        return 'sports'
    if any(kw in name_lower for kw in SPORT_KEYWORDS):
        return 'sports'

    # Concerts & performances
    if any(w in name_lower for w in ['concert', 'music', 'jazz', 'salsa',
                                     'band', 'choir', 'festival', 'dance',
                                     'theater', 'theatre', 'songwriters',
                                     'tapes', 'dj', 'entertainment', 'opera',
                                     'symphonic', 'marching', 'shakespeare',
                                     'marionette', 'puppet']):
        return 'concerts-performances'

    return 'family-community'


TAG_RULES = [
    # Sports
    (r'\bsoftball\b', 'softball'),
    (r'\bbaseball\b', 'baseball'),
    (r't[ -]?ball\b', 't-ball'),
    (r'\bsoccer\b', 'soccer'),
    (r'\btennis\b', 'tennis'),
    (r'\bkickball\b', 'kickball'),
    (r'\bpickleball\b', 'pickleball'),
    (r'\bbasketball\b', 'basketball'),
    (r'\bvolleyball\b', 'volleyball'),
    (r'\blacrosse\b', 'lacrosse'),
    (r'\brugby\b', 'rugby'),
    (r'\bfootball\b', 'football'),
    (r'\bcricket\b', 'cricket'),
    (r'\bfrisbee\b', 'frisbee'),
    (r'\bultimate\b', 'frisbee'),
    (r'\b(yacht\s*racing|model\s*yacht)\b', 'model-yachting'),
    (r'\b(skating|skate\s*circle|cpdsa|roller)\b', 'skating'),
    (r'\bbowling\b(?!.*\bgreen\b)', 'bowling'),
    # Open streets — NYC DOT hands a perimeter street to people on foot and on
    # bikes for the morning. Not a loop closure (the drives are already
    # car-free), so it must NOT get 'affects-loop' and its "loop is unusable"
    # framing — it's an opportunity, tagged for the people who'd want it.
    (r'\bsummer\s*streets\b', 'walk'),
    (r'\bsummer\s*streets\b', 'cycling'),
    (r'\bsummer\s*streets\b', 'free'),
    (r'\b(open\s*streets|car[\s-]*free)\b', 'walk'),
    # Walking / running / racing
    (r'\bwalk\b', 'walk'),
    (r'\bhike\b', 'hike'),
    (r'\brun\b(?!\w)', 'running'),
    (r'\brunning\b', 'running'),
    (r'\brace\b', 'race'),
    (r'\bmarathon\b', 'marathon'),
    (r'\b(5k|10k|15k|half\s*marathon)\b', 'race'),
    (r'\bjog(ger|ging)?\b', 'running'),
    # Cycling
    (r'\b(bike|biking|cycling|cyclist|bicycle)\b', 'cycling'),
    # Music / performance — specific subtypes emit BOTH the subtype and 'music'
    (r'\bjazz\b', 'jazz'),
    (r'\bjazz\b', 'music'),
    (r'\bsalsa\b', 'salsa'),
    (r'\bsalsa\b', 'music'),
    (r'\b(folk|folkdance|folkdancers)\b', 'folk'),
    (r'\b(folk|folkdance|folkdancers)\b', 'music'),
    (r'\b(hip[\s-]?hop|rap)\b', 'hip-hop'),
    (r'\b(hip[\s-]?hop|rap)\b', 'music'),
    (r'\bgospel\b', 'gospel'),
    (r'\bgospel\b', 'music'),
    (r'\bblues\b', 'blues'),
    (r'\bblues\b', 'music'),
    (r'\b(world\s*music|south\s*asian|afrobeat|afro[\s-]?cuban)\b', 'world-music'),
    (r'\b(world\s*music|afrobeat|afro[\s-]?cuban)\b', 'music'),
    (r'\b(latin\s*music|cumbia|merengue|bachata)\b', 'latin-music'),
    (r'\b(latin\s*music|cumbia|merengue|bachata)\b', 'music'),
    (r'\bdance\b', 'dance'),
    (r'\bballet\b', 'ballet'),
    (r'\bballet\b', 'dance'),
    (r'\b(concert|symphonic|symphony|orchestra|philharmonic|band|choir|dj|songwriter|musical|bluegrass|country)\b', 'music'),
    (r'\b(opera|operatic)\b', 'opera'),
    (r'\b(opera|operatic)\b', 'music'),
    # Theater — Shakespeare titles emit BOTH 'shakespeare' and 'theater'
    (r'\bshakespeare\b', 'shakespeare'),
    (r'\b(julius caesar|midsummer|macbeth|hamlet|romeo|king lear|othello|tempest|twelfth night|much ado)\b', 'shakespeare'),
    (r'\b(shakespeare|julius caesar|midsummer|macbeth|hamlet|romeo|king lear|othello|tempest|twelfth night|much ado)\b', 'theater'),
    (r'\b(theater|theatre|drama)\b', 'theater'),
    (r'\b(marionette|puppet)\b', 'puppet'),
    (r'\b(marionette|puppet)\b', 'theater'),
    (r'\b(comedy|stand[\s-]?up|improv)\b', 'comedy'),
    (r'\b(film|movie|cinema|screening)\b', 'film'),
    (r'\b(art|exhibit|gallery)\b', 'art'),
    (r'\bperformance\b', 'performance'),
    # Charity / fundraising
    (r'\b(charity|fundrais|gala|benefit|donation)\b', 'charity'),
    (r'\bgala\b', 'gala'),
    (r'\bluncheon\b', 'fundraiser'),
    # Family / kids
    (r'\b(kid|children|family|families)\b', 'family'),
    (r'\bbirthday\b', 'birthday'),
    (r'\b(school|hs\b|high school|middle school|elementary)\b', 'school-program'),
    (r'\b(camp|mini-?camp|workshop|class|lesson|training|tutorial)\b', 'education'),
    (r'\b(sss\s*cp|cpsports)\b', 'school-program'),
    # Private / ceremony
    (r'\bwedding\b', 'wedding'),
    (r'\belopement\b', 'wedding'),
    (r'\bceremony\b', 'ceremony'),
    (r'\b(memorial|funeral|tribute)\b', 'memorial'),
    (r'\bbar\s*mitzvah|bat\s*mitzvah\b', 'ceremony'),
    (r'\breception\b', 'reception'),
    (r'\bengagement\b', 'celebration'),
    (r'\b(party|celebration|reunion)\b', 'celebration'),
    (r'\bbaptism\b', 'ceremony'),
    # Outdoor / nature
    (r'\b(bird|birding|birds)\b', 'birds'),
    (r'\bnature\b', 'nature'),
    (r'\bgarden\b', 'garden'),
    (r'\b(picnic|cook[\s-]?out|bbq|barbecue|barbeque)\b', 'picnic'),
    (r'\b(fish|fishing)\b', 'fishing'),
    (r'\b(boat|boating|kayak|rowing|paddle)\b', 'boating'),
    # Wellness
    (r'\byoga\b', 'yoga'),
    (r'\byoga\b', 'wellness'),
    (r'\b(meditat|mindful)\b', 'meditation'),
    (r'\b(meditat|mindful)\b', 'wellness'),
    (r'\bfitness\b', 'fitness'),
    (r'\b(zumba|aerobic|pilates)\b', 'fitness'),
    (r'\bstretch\b', 'wellness'),
    (r'\b(support\s*group|resilience|grief|recovery)\b', 'support-group'),
    # Holidays — emit specific holiday tag AND umbrella holiday tag
    (r'\bjuneteenth\b', 'juneteenth'),
    (r'\bhalloween\b', 'halloween'),
    (r'\bthanksgiving\b', 'thanksgiving'),
    (r'\beaster\b', 'easter'),
    (r'\b(earth\s*day)\b', 'earth-day'),
    (r'\b(holiday|christmas|hanukkah|kwanzaa|halloween|thanksgiving|easter|juneteenth)\b', 'holiday'),
    (r'\b(pumpkin|harvest)\b', 'fall'),
    (r'\b(cherry blossom|blossom)\b', 'spring'),
    # Pets
    (r'\bdog\b', 'dogs'),
    (r'\bbark\b', 'dogs'),
    # Annual traditions
    (r'\b(annual|tradition)\b', 'annual-tradition'),
    (r'\b(frederick law olmsted|olmsted)\b', 'annual-tradition'),
    (r'\b(open house ny|ohny)\b', 'annual-tradition'),
    (r'\b(great pumpkin|harvest festival|pumpkin flotilla|holiday lighting|fall foliage)\b', 'annual-tradition'),
    # Cultural communities
    (r'\b(LGBTQ|pride|queer)\b', 'lgbtq'),
    (r'\b(south\s*asian|latino|latina|latine|latinx|aapi|asian\s*american|black\s*history|hispanic|caribbean|african|chinese|korean|japanese|indian)\b', 'cultural'),
    # Free
    (r'\bfree\b', 'free'),
    # Closures / maintenance
    (r'\b(lawn closure|meadow closure)\b', 'closure'),
    (r'\bmaintenance\b', 'maintenance'),
    # Gatherings
    (r'\b(meet[\s-]?up|meetup|social|mixer|hangout|gathering)\b', 'social'),
    (r'\bmeeting\b', 'meeting'),
    (r'\b(rally|demonstration|protest|march\s*for)\b', 'rally'),
    (r'\b(spiritual|prayer|unity|vigil|faith)\b', 'spiritual'),
    (r'\bcommemoration\b', 'commemoration'),
    # Other
    (r'\b(chess|checkers)\b', 'chess'),
    (r'\b(festival|fair)\b', 'festival'),
    (r'\bparade\b', 'parade'),
    (r'\b(speech|talk|lecture|seminar|forum|keynote)\b', 'talk'),
    (r'\bpanel\b', 'panel'),
    (r'\b(book|reading|poetry|writer|literary|author)\b', 'literature'),
    (r'\b(food\s*truck|culinary|cooking|tasting)\b', 'food'),
    (r'\b(market|farmers\s*market|farm\s*stand)\b', 'market'),
    (r'\b(media|press|interview)\b', 'media'),
    (r'\b(history|historic|heritage)\b', 'history'),
    (r'\b(adventure|exploration|expedition)\b', 'adventure'),
]

# Slug → Title Case display value. The site stores tags in this human-readable
# Title Case form (single metadata system, no separate `category` field).
TAG_DISPLAY = {
    'centralpark-com': 'centralpark.com',
    'annual-tradition': 'Annual Tradition', 'baseball': 'Baseball', 'birds': 'Birds',
    'birthday': 'Birthday', 'bowling': 'Bowling', 'celebration': 'Celebration',
    'ceremony': 'Ceremony', 'chess': 'Chess', 'closures': 'Closures',
    'concerts-performances': 'Concerts & Performances', 'cultural': 'Cultural',
    'dance': 'Dance', 'earth-day': 'Earth Day', 'education': 'Education',
    'family': 'Family', 'family-community': 'Family & Community',
    'festival': 'Festival', 'film': 'Film', 'folk': 'Folk', 'free': 'Free',
    'fundraiser': 'Fundraiser', 'holiday': 'Holiday', 'jazz': 'Jazz',
    'juneteenth': 'Juneteenth', 'kickball': 'Kickball', 'maintenance': 'Maintenance',
    'media': 'Media', 'meeting': 'Meeting', 'memorial': 'Memorial',
    'model-yachting': 'Model Yachting', 'music': 'Music', 'panel': 'Panel',
    'performance': 'Performance', 'picnic': 'Picnic', 'private-booking': 'Private Booking',
    'private-events': 'Private Events', 'race': 'Race', 'rally': 'Rally',
    'reception': 'Reception', 'running': 'Running', 'runs-races': 'Runs & Races',
    'salsa': 'Salsa', 'school-program': 'School Program', 'shakespeare': 'Shakespeare',
    'skating': 'Skating', 'soccer': 'Soccer', 'social': 'Social', 'softball': 'Softball',
    'spiritual': 'Spiritual', 'sports': 'Sports', 'support-group': 'Support Group',
    't-ball': 'T-Ball', 'talk': 'Talk', 'tennis': 'Tennis', 'theater': 'Theater',
    'walk': 'Walk', 'wedding': 'Wedding', 'wellness': 'Wellness',
    'world-music': 'World Music', 'yoga': 'Yoga', 'youth': 'Youth',
    'hike': 'Hike', 'marathon': 'Marathon', 'cycling': 'Cycling',
    'pickleball': 'Pickleball', 'volleyball': 'Volleyball', 'basketball': 'Basketball',
    'lacrosse': 'Lacrosse', 'rugby': 'Rugby', 'football': 'Football', 'cricket': 'Cricket',
    'frisbee': 'Frisbee', 'hip-hop': 'Hip-Hop', 'gospel': 'Gospel', 'blues': 'Blues',
    'latin-music': 'Latin Music', 'ballet': 'Ballet', 'opera': 'Opera',
    'puppet': 'Puppet', 'comedy': 'Comedy', 'art': 'Art', 'charity': 'Charity',
    'gala': 'Gala', 'meditation': 'Meditation', 'fitness': 'Fitness',
    'nature': 'Nature', 'garden': 'Garden', 'fishing': 'Fishing', 'boating': 'Boating',
    'dogs': 'Dogs', 'halloween': 'Halloween', 'thanksgiving': 'Thanksgiving',
    'easter': 'Easter', 'spring': 'Spring', 'fall': 'Fall', 'lgbtq': 'LGBTQ',
    'literature': 'Literature', 'food': 'Food', 'market': 'Market', 'parade': 'Parade',
    'commemoration': 'Commemoration', 'history': 'History', 'adventure': 'Adventure',
    'community': 'Community',
    # Source 5/6 additions:
    'affects-loop': 'Affects Loop',     # event impinges on the runner/cyclist loop
    'group-ride': 'Group Ride',         # NYCC and similar club rides
    'nycc': 'NYCC',                     # source tag for New York Cycle Club
    'sig': 'SIG',                       # NYCC Special Interest Group training rides
    'sts': 'STS',                       # NYCC Saturday Training Series
}


# Event-name patterns for events that historically occupy the runner/cyclist loop.
# Hits add both `race` (so runner/cyclist tag-includes catch them) and `affects-loop`
# (the brand hard-include rule). These are events the permit feed lists with vague
# tags like "Family & Community" but that materially close drives — the AIDS-Walk-gap
# pattern. Keep this list small and specific; broad patterns over-tag.
LOOP_IMPACT_NAME_PATTERNS = [
    r'\bcorporate\s+challenge\b',                  # J.P. Morgan Corporate Challenge — Wed evening 3.5mi loop race
    r'\baids\s+walk\b',                            # AIDS Walk NY — also in charity-walks.yml; defense in depth
    r'\bachilles\s+hope\s+and\s+possibility\b',    # NYRR Achilles Hope & Possibility
    r'\bnyc\s+marathon\b',
    r"\bnyc\s+half\b",
    r"\bwomen'?s\s+half\b",
    r'\bmini\s+10k\b',
    r'\bmidnight\s+run\b',
    r'\bjoe\s+kleinerman\b',                       # NYRR Joe Kleinerman 10K (typical CP loop race)
    r'\bted\s+corbitt\b',                          # NYRR Ted Corbitt 15K
    r'\bmanhattan\s+10k\b',
    r'\bhealthy\s+kidney\b',                       # NYRR Healthy Kidney 10K
    r'\brace\s+for\s+the\s+cure\b',                # Susan G. Komen — Bandshell staging, full loop
    r'\bbuddy\s+walk\b',                           # NDSS NYC Buddy Walk — Bandshell + Dead Road
    r'\bfifth\s+avenue\s+mile\b',                  # NYRR 5th Ave Mile — closes the SE corner approaches
]


def detects_loop_impact(name):
    """Return True if the event name matches a known loop-occupying event pattern.
    Used to override the affects-loop tag when the permit feed under-tags."""
    text = (name or '').lower()
    return any(re.search(p, text, re.IGNORECASE) for p in LOOP_IMPACT_NAME_PATTERNS)


# Canonical place names that ARE the runner/cyclist loop. A permit whose primary
# matched place is one of these is occupying road, whatever the permit feed calls
# the event — so it gets `affects-loop` regardless of title or tags.
#
# This exists because LOOP_IMPACT_NAME_PATTERNS is a name allow-list and can only
# catch events we already know by name. The CRCA Central Park Racing Series held
# East Drive 4:00–8:30 AM on four August 2026 dates tagged nothing but
# "Family & Community" — it was caught by hand, not by the pipeline, which is the
# exact failure the affects-loop rule exists to prevent. Location is the durable
# signal: you cannot hold East Drive without affecting the loop.
#
# Deliberately excludes the transverses and cross drives (66th/79th/86th/97th,
# Terrace Drive, 102nd Street Cross Drive) — those carry staging permits that
# don't close the loop itself, and including them over-tags.
LOOP_PLACE_NAMES = {
    'East Drive',
    'West Drive',
    'Center Drive',
    'Ted Corbitt Loop',
    # The permit feed names the drives in segments as well as whole, and all
    # three segment names are the loop itself — not a transverse or a cross
    # drive — so they belong here by the same rule as the drives above.
    #
    # 'Lower Loop' was added first: the Terry Fox Run's event_location reads
    # "Bandshell Plaza, Lower Loop" and scored no loop impact until then. That
    # fix patched the one instance instead of the category, and the other two
    # names stayed missing for two months:
    #
    #   2026-11-07  Saving the Elephants Run     "Bandshell Plaza, Upper Loop"
    #               -> no loop impact, missed in that week's editions entirely.
    #   2026-11-14  Walk to End Alzheimer's      "Bandshell Plaza, Lower Loop,
    #               Center Loop, Dead Road North" -> flagged, but only because
    #               the permit happened to also name Lower Loop. Center Loop
    #               alone would have gone through unflagged.
    #
    # occupies_loop()'s own docstring cited a "Center Loop" permit as the
    # reason permit_sourced widens the match to any position — while the name
    # it cited was in neither this set nor the place vocabulary.
    'Lower Loop',
    'Center Loop',
    'Upper Loop',
}


def occupies_loop(places, permit_sourced=False):
    """Return True if the event is sited on a park drive.

    `places` is the match_places() result — a list of {'name', 'category'} dicts
    in source order.

    By default only the primary (first) match counts: a drive appearing as a
    secondary landmark usually means prose mentioned it in passing, not that the
    permit took the road. That guard is about *narrative* place lists — NYRR race
    descriptions, Conservancy blurbs, venue names.

    `permit_sourced=True` widens it to ANY match, and is correct only when
    `places` came from a permit's own `event_location` field. That field is not
    prose: every comma-separated part is ground the permit actually covers, so a
    drive in position four is as real as one in position one. Grete's Great
    Gallop lists the cross drive first and West/East Drive and Center Loop after
    it — primary-only read that as "not on the loop," which is exactly backwards.
    """
    if not places:
        return False
    if permit_sourced:
        return any(p.get('name') in LOOP_PLACE_NAMES for p in places)
    return places[0].get('name') in LOOP_PLACE_NAMES


def get_tags(name, event_type, category=None, places=None, permit_sourced=False):
    """Return a sorted list of Title Case tag values.

    `category` is an internal slug (still used for category-based tag emission
    and for the closure/maintenance/education roll-up rules); it is not written
    to the event file as a separate field — it's folded into tags.

    `places` is the match_places() result, used to force `affects-loop` on
    permits sited on a park drive. See LOOP_PLACE_NAMES.

    `permit_sourced` marks `places` as coming from a permit's own location list
    rather than from prose — see occupies_loop().
    """
    text = (name + ' ' + (event_type or '')).lower()
    slugs = set()
    for pattern, tag in TAG_RULES:
        if re.search(pattern, text, re.IGNORECASE):
            slugs.add(tag)
    # Known loop-occupying events the permit feed under-tags (Corporate Challenge etc.)
    if detects_loop_impact(name):
        slugs.add('affects-loop')
        slugs.add('race')
    # Sited on a park drive — the permit takes road no matter what it's called.
    if occupies_loop(places, permit_sourced=permit_sourced):
        slugs.add('affects-loop')
        slugs.add('race')
    # Sport-type roll-up
    if event_type in ('Sport - Adult', 'Sport - Youth'):
        slugs.add('sports')
        if event_type == 'Sport - Youth':
            slugs.add('youth')
    if slugs & {'softball','baseball','t-ball','soccer','tennis','kickball','pickleball','basketball','volleyball','lacrosse','rugby','football','cricket'}:
        slugs.add('sports')
    # Category-based tags
    if category == 'private-events':
        slugs.add('private-booking')
    if category == 'closures':
        slugs.add('closures')
    if category == 'maintenance':
        slugs.add('maintenance')
    if category == 'education':
        slugs.add('education')
    # Always include the category itself as a tag (single-dimension filtering)
    if category:
        slugs.add(category)
    # Consolidate singular `closure` into plural `closures`
    if 'closure' in slugs:
        slugs.discard('closure')
        slugs.add('closures')
    # Fallback
    if not slugs:
        slugs.add('community')
    return sorted({TAG_DISPLAY.get(s, s.replace('-', ' ').title()) for s in slugs})


def _location_parts(loc):
    """Split a raw permit location into cleaned, de-prefixed parts."""
    parts = []
    for p in loc.split(','):
        p = re.sub(r'^Central Park:\s*', '', p.strip())
        if p:
            parts.append(p)
    return parts


def clean_location(loc):
    """DISPLAY form — first two parts, plus any drive or loop the permit names.

    Deliberately lossy for ordinary events, to keep event cards readable. Never
    match places against this; use clean_location_full() for that.

    The one thing it will not drop is road. Truncating to two parts was telling
    readers the Big Apple Triathlon was at "Cherry Hill, Wagner Cove" when its
    permit covers Center, West and East Drive, the Lower Loop, the 72nd Street
    Cross Drive and two more — and an all-day "Party" at Cedar Hill was hiding
    East Drive until 8 PM. The loop flag was correct in both cases; the line a
    reader actually looks at was not. 6 of 1,102 events in the 2026-10-09 pull
    omitted a drive or loop this way, so the extra names are rare enough to cost
    card width almost nowhere and matter enormously where they appear.
    """
    parts = _location_parts(loc)
    shown = parts[:2]
    for p in parts[2:]:
        if p in LOOP_PLACE_NAMES and p not in shown:
            shown.append(p)
    return ', '.join(shown)


def clean_location_full(loc):
    """MATCHING form — every part the permit names, nothing dropped.

    The permit feed lists each parcel a permit covers, comma-separated. Truncating
    to two before match_places() ran was silently discarding real permitted ground:
    NYRR Grete's Great Gallop 10K (permit 892315) names five locations — 72nd Street
    Cross Drive, West Drive, East Drive, Bandshell Plaza, Center Loop — and the
    merge only ever saw the first two. That cost the event its `affects-loop` tag,
    because the surviving primary match was a cross drive, which LOOP_PLACE_NAMES
    deliberately excludes. 21 of 1,817 records in the 2026-08-16 pull carry more
    than two parts, so display stays truncated and only matching sees the full list.
    """
    return ', '.join(_location_parts(loc))


CAT_IMAGES_DIR = '/assets/images/categories'
TAG_IMAGES_DIR = '/assets/images/tags'

# Available tag images (kept in sync with assets/images/tags/)
HAVE_TAG_IMAGES = set()
HAVE_CAT_IMAGES = set()
_tag_path = os.path.join(REPO_ROOT, 'assets', 'images', 'tags')
_cat_path = os.path.join(REPO_ROOT, 'assets', 'images', 'categories')
if os.path.isdir(_tag_path):
    for _f in os.listdir(_tag_path):
        if _f.endswith('.png'):
            HAVE_TAG_IMAGES.add(_f[:-4])
if os.path.isdir(_cat_path):
    for _f in os.listdir(_cat_path):
        if _f.endswith('.png'):
            HAVE_CAT_IMAGES.add(_f[:-4])

# Tag priority — most specific first
TAG_PRIORITY = [
    'walk','race','running','marathon','cycling','skating','yoga','meditation','wellness','fitness',
    'softball','baseball','tennis','soccer','kickball','pickleball','frisbee','bowling','model-yachting',
    'jazz','salsa','folk','hip-hop','gospel','blues','world-music','latin-music',
    'shakespeare','puppet','comedy','ballet','dance','theater','opera','film','art','music',
    'birds','garden','fishing','boating','nature','picnic','dogs',
    'wedding','ceremony','memorial','reception','birthday','celebration','gala','charity','fundraiser',
    'school-program','education','family',
    'juneteenth','halloween','thanksgiving','easter','earth-day','holiday','spring','fall','annual-tradition',
    'cultural','lgbtq','support-group','spiritual',
    'chess','festival','parade','market','food','literature','talk','panel','meeting','social','rally','media','free',
    'commemoration','history','adventure',
    'closure','lawn','maintenance',
]

def get_image(category, location, tags=None):
    """Pick the most specific tag-based image, falling back to the category image.

    `tags` are Title Case display values (e.g., "Runs & Races"). Image asset
    filenames stay kebab-case (`runs-races.png`), so we slugify each tag back
    to its asset filename before matching.
    """
    if tags:
        tag_slugs = {slugify(t) for t in tags}
        for slug in TAG_PRIORITY:
            if slug in tag_slugs and slug in HAVE_TAG_IMAGES:
                return f"{TAG_IMAGES_DIR}/{slug}.png"
    if category in HAVE_CAT_IMAGES:
        return f"{CAT_IMAGES_DIR}/{category}.png"
    return '/assets/images/event-3.avif'


def make_description(name, event_type, location):
    if 'lawn closure' in name.lower() or 'meadow closure' in name.lower():
        return "Scheduled lawn closure at " + location + " for maintenance and restoration."
    if event_type == 'Sport - Adult':
        return name + " at " + location + ". Adult league permitted event in Central Park."
    if event_type == 'Sport - Youth':
        return name + " at " + location + ". Youth league permitted event in Central Park."
    if 'wedding' in name.lower() or 'elopement' in name.lower():
        return "Private ceremony at " + location + " in Central Park."
    return name + " at " + location + " in Central Park."


def yaml_safe(text):
    return text.replace('\\', '\\\\').replace('"', '\\"')


def slugify(text):
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[\s_]+', '-', text)
    text = re.sub(r'-+', '-', text)
    return text[:80].strip('-')


# ── Index existing events by (event_id + date) since events recur ──────
existing_by_key = {}  # (event_id, date) -> { 'path': ..., 'content': ... }
existing_event_ids = set()  # all event_ids seen in directory (for "left alone" detection)
for fname in sorted(os.listdir(EVENTS_DIR)):
    if not fname.endswith('.md'):
        continue
    filepath = os.path.join(EVENTS_DIR, fname)
    with open(filepath) as f:
        content = f.read()
    eid_match = re.search(r'^event_id:\s*"(.+?)"', content, re.MULTILINE)
    if not eid_match:
        continue
    eid = eid_match.group(1)
    existing_event_ids.add(eid)
    date_match = re.search(r'^date:\s*(\S+)', content, re.MULTILINE)
    date = date_match.group(1) if date_match else ''
    key = (eid, date)
    existing_by_key.setdefault(key, []).append({
        'path': filepath,
        'fname': fname,
        'content': content,
    })

dup_count = sum(1 for files in existing_by_key.values() if len(files) > 1)
total_files = sum(len(files) for files in existing_by_key.values())
print(f"Indexed {total_files} files across {len(existing_by_key)} unique (event_id, date) combos ({dup_count} duplicates)")

TODAY = datetime.now().strftime('%Y-%m-%d')

# Remove past event files left over from previous runs
_purged_past = 0
for (eid, date), files in list(existing_by_key.items()):
    if date and date < TODAY:
        for info in files:
            os.remove(info['path'])
            _purged_past += 1
        del existing_by_key[(eid, date)]
if _purged_past:
    print(f"Purged {_purged_past} past event files (date < {TODAY})")


# ── Process latest events from API ────────────────────────────────────
with open(LATEST_JSON) as f:
    latest = json.load(f)

print(f"Loaded {len(latest)} latest events from API")


def expand_long_span_rows(rows):
    """Expand a single-row permit that spans days into one row per day.

    Open Data files permits in two different shapes and we only handled one.
    Most arrive as ONE ROW PER OCCURRENCE — permit 897230 (Thanksgiving parade
    bleachers) has four rows for its four days. But some arrive as A SINGLE ROW
    CARRYING THE WHOLE SPAN in start_date_time/end_date_time.

    The loop below writes one file per row and dates it from start_date_time,
    so a single-row span produced exactly one file, dated its FIRST day. The
    daily past-event purge then deleted that file the next morning, while the
    permit stayed in force. Found 2026-11-27 on permit 963800, "100th Macy's
    Thanksgiving Day Parade - Grandstands", which holds the Central Park West
    sidewalks from 65th north through the 70s from 2026-11-04 08:00 to
    2026-12-05 17:00: a 31-day permit on the park's entire western boundary
    that had been invisible to the site since 2026-11-05.

    Expanding gives each day of the hold its own file, which is what the
    per-occurrence permits already produce, so everything downstream — the
    (event_id, date) dedupe, the purge, the digest window — works unchanged.

    Deliberately conservative in two ways:

    - Only when the permit has exactly ONE row. Multi-row permits are already
      per-occurrence; expanding them would duplicate days.
    - Only when end_date is at least 2 days after start_date. A one-boundary
      span is usually an overnight event (22:00 to 02:00), not a series, and
      splitting those would invent a second day. Those keep the old behaviour.

    Times are set so the hold reads continuously: the first day runs from its
    real start to 23:59, interior days are full days, and the last day runs to
    its real end time.
    """
    by_id = defaultdict(list)
    for r in rows:
        by_id[r.get('event_id', '')].append(r)

    out = []
    expanded_report = []
    for r in rows:
        eid = r.get('event_id', '')
        if len(by_id.get(eid, [])) != 1:
            out.append(r)
            continue
        try:
            s = datetime.fromisoformat(r['start_date_time'].replace('.000', ''))
            e = datetime.fromisoformat(r['end_date_time'].replace('.000', ''))
        except Exception:
            out.append(r)
            continue
        span_days = (e.date() - s.date()).days
        if span_days < 2:
            out.append(r)
            continue
        if span_days > 400:
            # Almost certainly a data error rather than a real permit. Leave it
            # as-is and say so rather than writing 400 files.
            print(f"  long-span: NOT expanding {eid} — span of {span_days} days "
                  f"looks like bad data ({s.date()} -> {e.date()})")
            out.append(r)
            continue

        for n in range(span_days + 1):
            day = s.date() + timedelta(days=n)
            first, last = (n == 0), (n == span_days)
            day_start = s if first else datetime.combine(day, dtime(0, 0))
            day_end = e if last else datetime.combine(day, dtime(23, 59))
            clone = dict(r)
            clone['start_date_time'] = day_start.isoformat(timespec='seconds')
            clone['end_date_time'] = day_end.isoformat(timespec='seconds')
            out.append(clone)
        expanded_report.append((eid, r.get('event_name', '?'), s.date(), e.date(),
                                span_days + 1))

    for eid, nm, sd, ed, ndays in expanded_report:
        print(f"  long-span: expanded {eid} \"{nm[:44]}\" "
              f"{sd} -> {ed} into {ndays} daily rows")
    return out


_before = len(latest)
latest = expand_long_span_rows(latest)
if len(latest) != _before:
    print(f"Long-span expansion: {_before} rows -> {len(latest)}")


def load_superseded_permit_ids():
    """Permit IDs a curated charity-walks.yml entry has claimed.

    When a curated race later appears in the permit feed you get two events for
    the same race from different ID namespaces, and the (event_id, date) dedupe
    cannot catch it — they are legitimately different ids. Both then render on
    /events/ and both land in the weekly email brief.

    Dropping the curated entry (the old advice) is the wrong trade: the permit
    record carries generic boilerplate, while the curated entry carries the
    organizer, the route impact, the registration status and the audience tags.
    So the curated entry wins and names the permit it supersedes here.
    """
    claimed = {}
    if not os.path.exists(CHARITY_WALKS_PATH):
        return claimed
    with open(CHARITY_WALKS_PATH) as fh:
        data = yaml.safe_load(fh) or {}
    for entry in (data.get('walks') or []):
        for pid in (entry.get('supersedes_permit_ids') or []):
            claimed[str(pid)] = entry.get('id', '?')
    return claimed


SUPERSEDED_PERMIT_IDS = load_superseded_permit_ids()
superseded_skipped = 0
if SUPERSEDED_PERMIT_IDS:
    print(f"Superseded permit ids (curated entry wins): "
          f"{', '.join(sorted(SUPERSEDED_PERMIT_IDS))}")

slug_counts = defaultdict(int)
created = 0
updated = 0
skipped_unmatched = 0
skipped_invalid = 0
skipped_past = 0
unmatched_locs = set()
api_event_ids = set()
api_keys = set()

# Pre-allocate slug counts from existing files (so we don't collide)
for fname in os.listdir(EVENTS_DIR):
    if fname.endswith('.md'):
        # Strip the trailing -N suffix and -YYYY-MM-DD
        base = fname[:-3]  # remove .md
        m = re.match(r'^(.+?-\d{4}-\d{2}-\d{2})(?:-(\d+))?$', base)
        if m:
            slug_counts[m.group(1)] = max(slug_counts[m.group(1)], int(m.group(2)) if m.group(2) else 1)

for event in latest:
    eid = event.get('event_id', '')
    if not eid:
        skipped_invalid += 1
        continue

    # A curated charity-walks.yml entry already covers this permit, with better
    # copy. Skip it and delete any file a previous run wrote for it.
    if eid in SUPERSEDED_PERMIT_IDS:
        superseded_skipped += 1
        for _key in [k for k in existing_by_key if k[0] == eid]:
            for _info in existing_by_key.pop(_key):
                if os.path.exists(_info['path']):
                    os.remove(_info['path'])
                    print(f"  superseded: removed {_info['fname']} "
                          f"(permit {eid} -> {SUPERSEDED_PERMIT_IDS[eid]})")
        continue

    api_event_ids.add(eid)
    # api_keys updated below once date_str is computed

    raw_name = event.get('event_name', 'Event')
    name = clean_title(raw_name)
    raw_location = event.get('event_location', '')
    location = clean_location(raw_location)          # display
    match_location = clean_location_full(raw_location)  # matching — see docstring
    event_type = event.get('event_type', '')

    try:
        start = datetime.fromisoformat(event['start_date_time'].replace('.000', ''))
        end = datetime.fromisoformat(event['end_date_time'].replace('.000', ''))
    except Exception:
        skipped_invalid += 1
        continue

    all_places = match_places(match_location)
    if not all_places:
        skipped_unmatched += 1
        unmatched_locs.add(match_location)
        continue
    place = all_places[0]

    # NYRR enrichment: dedupe-merge landmarks discovered in the race detail
    # description/course text, and collect boroughs touched by the route.
    nyrr_rec = find_nyrr_record(name, start.year)
    nyrr_boroughs = []
    if nyrr_rec:
        extra_places, nyrr_boroughs = enrich_places_from_nyrr(nyrr_rec)
        existing_names = {p['name'] for p in all_places}
        for p in extra_places:
            if p['name'] not in existing_names:
                all_places.append(p)
                existing_names.add(p['name'])

    category = categorize(name, event_type, all_places)
    tags = get_tags(name, event_type, category, all_places, permit_sourced=True)
    image = get_image(category, location, tags)
    description = make_description(name, event_type, location)
    date_str = start.strftime('%Y-%m-%d')
    if date_str < TODAY:
        skipped_past += 1
        continue
    time_str = start.strftime('%H:%M')
    end_time_str = end.strftime('%H:%M')
    cb = event.get('community_board', '').rstrip(', ')
    pp = event.get('police_precinct', '').rstrip(', ')

    key = (eid, date_str)
    api_keys.add(key)
    is_new = key not in existing_by_key

    lines = []
    lines.append('---')
    lines.append('title: "' + yaml_safe(name) + '"')
    lines.append('date: ' + date_str)
    lines.append('time: "' + time_str + '"')
    lines.append('end_time: "' + end_time_str + '"')
    lines.append('location: "' + yaml_safe(location) + '"')
    lines.append('place: "' + yaml_safe(place['name']) + '"')
    lines.append('place_category: "' + place['category'] + '"')
    if len(all_places) > 1:
        lines.append('places:')
        for p in all_places:
            lines.append('  - "' + yaml_safe(p['name']) + '"')
        lines.append('place_categories:')
        for p in all_places:
            lines.append('  - "' + p['category'] + '"')
    if nyrr_boroughs:
        lines.append('boroughs:')
        for b in nyrr_boroughs:
            lines.append('  - "' + b + '"')
    lines.append('image: "' + image + '"')
    lines.append('description: "' + yaml_safe(description) + '"')
    lines.append('event_id: "' + eid + '"')
    lines.append('event_type: "' + event_type + '"')
    lines.append('event_borough: "Manhattan"')
    lines.append('community_board: "' + cb + '"')
    lines.append('police_precinct: "' + pp + '"')
    if 'Affects Loop' in tags:
        lines.append('affects_loop: true')
    lines.append('tags:')
    for tag in tags:
        lines.append('  - "' + yaml_safe(tag) + '"')
    if nyrr_rec:
        lines.append('nyrr:')
        # `date` carries NYRR's official race date and gun time (e.g.
        # "September 13, 2026 7:25 AM"). The top-level time/end_time come from
        # the permit, which for a race is an all-day road-closure footprint
        # (00:00-23:59) and says nothing about when the race actually starts.
        # Both are true; this is the one a runner needs.
        for fld in ('event_item_id', 'distance', 'hashtag',
                    'course_map', 'race_photo', 'race_logo',
                    'ical_url', 'strava_club', 'source_url', 'date'):
            val = nyrr_rec.get(fld)
            if val:
                lines.append('  ' + fld + ': "' + yaml_safe(str(val)) + '"')
        if nyrr_rec.get('total_finishers'):
            lines.append('  total_finishers: ' + str(nyrr_rec['total_finishers']))
        if nyrr_rec.get('sponsors'):
            lines.append('  sponsors:')
            for s in nyrr_rec['sponsors']:
                lines.append('    - "' + yaml_safe(s) + '"')
    lines.append('---')
    lines.append('')
    lines.append(name + ' takes place at ' + location + ' in Central Park on ' + start.strftime('%A, %B %-d, %Y') + '.')
    lines.append('')
    lines.append('## Event Details')
    lines.append('')
    lines.append('- **Event:** ' + name)
    lines.append('- **Date:** ' + start.strftime('%A, %B %-d, %Y'))
    lines.append('- **Time:** ' + start.strftime('%-I:%M %p') + ' - ' + end.strftime('%-I:%M %p'))
    lines.append('- **Location:** ' + location + ', Central Park')
    lines.append('- **Place:** ' + place['name'])
    lines.append('- **Type:** ' + event_type)
    lines.append('- **Event ID:** ' + eid)
    lines.append('')

    if category == 'closures':
        lines.append('## What to Know')
        lines.append('')
        lines.append('This is a scheduled closure or restricted access event. Please plan alternative routes if you typically use this area of the park during the closure period.')
    elif 'Sport' in event_type or category == 'sports':
        lines.append('## About This Event')
        lines.append('')
        lines.append('This is a permitted ' + (event_type.lower() if event_type else 'sports') + ' event at ' + location + '. The area may have restricted access during the event period.')
    else:
        lines.append('## About This Event')
        lines.append('')
        lines.append(name + ' is a permitted event taking place at ' + location + ' in Central Park. Contact the event organizers for more details about attendance and participation.')
    lines.append('')

    new_content = '\n'.join(lines)

    if is_new:
        # Create new file with new slug
        base_slug = slugify(name) + '-' + date_str
        slug_counts[base_slug] += 1
        slug = base_slug if slug_counts[base_slug] == 1 else base_slug + '-' + str(slug_counts[base_slug])
        filepath = os.path.join(EVENTS_DIR, slug + '.md')
        with open(filepath, 'w') as f:
            f.write(new_content)
        created += 1
    else:
        # Update first file matching (event_id, date), delete any duplicates
        existing_files = existing_by_key[key]
        keeper = existing_files[0]
        if keeper['content'] != new_content:
            with open(keeper['path'], 'w') as f:
                f.write(new_content)
            updated += 1
        for dup in existing_files[1:]:
            try:
                os.remove(dup['path'])
            except FileNotFoundError:
                pass

# ── Source 6: Curated charity walks (charity-walks.yml) ───────────────
charity_created = 0
charity_updated = 0
charity_skipped_no_date = 0
charity_skipped_unmatched = 0
current_year = datetime.now().year
if os.path.exists(CHARITY_WALKS_PATH):
    with open(CHARITY_WALKS_PATH) as f:
        cw_data = yaml.safe_load(f) or {}
    walks = cw_data.get('walks') or []
    for entry in walks:
        wid = entry.get('id')
        if not wid:
            continue
        date_str = (entry.get('dates') or {}).get(str(current_year))
        if not date_str:
            charity_skipped_no_date += 1
            continue
        if date_str < TODAY:
            continue
        eid = f'charity-{wid}-{date_str}'
        api_event_ids.add(eid)
        name = entry.get('title') or wid
        location = entry.get('location') or ''
        all_places = match_places(location)
        if not all_places:
            charity_skipped_unmatched += 1
            unmatched_locs.add(location)
            continue
        place = all_places[0]
        time_str = entry.get('start_time') or '09:00'
        end_time_str = entry.get('end_time') or '12:00'
        event_type = entry.get('event_type') or 'Charity Walk'
        event_borough = entry.get('event_borough') or 'Manhattan'
        source_url = entry.get('source_url') or ''
        description = (entry.get('description') or '').strip().replace('\n', ' ')
        description = re.sub(r'\s+', ' ', description)
        if not description:
            description = make_description(name, event_type, location)

        # Build tag set: get_tags() handles 'walk'/'run' patterns from the title.
        # Then merge in author-supplied tags and the affects-loop flag.
        cat = 'runs-races'
        tag_slugs = set()
        for t in get_tags(name, event_type, cat):
            # get_tags returns Title Case; convert back to slug for dedupe
            tag_slugs.add(slugify(t))
        for t in (entry.get('tags') or []):
            tag_slugs.add(t)
        if entry.get('affects_loop'):
            tag_slugs.add('affects-loop')
        tag_list = sorted({
            TAG_DISPLAY.get(s, s.replace('-', ' ').title())
            for s in tag_slugs
        })
        image = get_image(cat, location, tag_list)

        key = (eid, date_str)
        api_keys.add(key)
        is_new = key not in existing_by_key

        date_dt = datetime.strptime(date_str, '%Y-%m-%d')
        lines = []
        lines.append('---')
        lines.append('title: "' + yaml_safe(name) + '"')
        lines.append('date: ' + date_str)
        lines.append('time: "' + time_str + '"')
        lines.append('end_time: "' + end_time_str + '"')
        lines.append('location: "' + yaml_safe(location) + '"')
        lines.append('place: "' + yaml_safe(place['name']) + '"')
        lines.append('place_category: "' + place['category'] + '"')
        if len(all_places) > 1:
            lines.append('places:')
            for p in all_places:
                lines.append('  - "' + yaml_safe(p['name']) + '"')
            lines.append('place_categories:')
            for p in all_places:
                lines.append('  - "' + p['category'] + '"')
        lines.append('image: "' + image + '"')
        lines.append('description: "' + yaml_safe(description) + '"')
        lines.append('event_id: "' + eid + '"')
        lines.append('event_type: "' + event_type + '"')
        lines.append('event_borough: "' + event_borough + '"')
        lines.append('source: "charity-walks.yml"')
        if source_url:
            lines.append('source_url: "' + yaml_safe(source_url) + '"')
        if entry.get('organizer'):
            lines.append('organizer: "' + yaml_safe(entry['organizer']) + '"')
        if entry.get('expected_attendance'):
            lines.append('expected_attendance: ' + str(entry['expected_attendance']))
        if entry.get('affects_loop'):
            lines.append('affects_loop: true')
        lines.append('tags:')
        for tag in tag_list:
            lines.append('  - "' + yaml_safe(tag) + '"')
        lines.append('---')
        lines.append('')
        lines.append(description)
        lines.append('')
        lines.append('## Event Details')
        lines.append('')
        lines.append('- **Event:** ' + name)
        lines.append('- **Date:** ' + date_dt.strftime('%A, %B %-d, %Y'))
        if entry.get('opening_ceremony_time'):
            lines.append('- **Opening Ceremony:** ' + entry['opening_ceremony_time'])
        lines.append('- **Time:** ' + time_str + ' – ' + end_time_str)
        lines.append('- **Location:** ' + location + ', Central Park')
        if entry.get('organizer'):
            lines.append('- **Organizer:** ' + entry['organizer'])
        if source_url:
            lines.append('- **Official site:** ' + source_url)
        lines.append('')
        if entry.get('route_impact'):
            ri = re.sub(r'\s+', ' ', entry['route_impact'].strip())
            lines.append('## Route Impact')
            lines.append('')
            lines.append(ri)
            lines.append('')

        new_content = '\n'.join(lines)

        if is_new:
            base_slug = slugify(name) + '-' + date_str
            slug_counts[base_slug] += 1
            slug = base_slug if slug_counts[base_slug] == 1 else base_slug + '-' + str(slug_counts[base_slug])
            filepath = os.path.join(EVENTS_DIR, slug + '.md')
            with open(filepath, 'w') as f:
                f.write(new_content)
            charity_created += 1
        else:
            existing_files = existing_by_key[key]
            keeper = existing_files[0]
            if keeper['content'] != new_content:
                with open(keeper['path'], 'w') as f:
                    f.write(new_content)
                charity_updated += 1
            for dup in existing_files[1:]:
                try:
                    os.remove(dup['path'])
                except FileNotFoundError:
                    pass


# ── Source 5: NYCC group rides (nycc-rides.json cache) ────────────────
# Read-only consumer of the cache produced by a separate fetch step.
# If the cache is absent, log and continue — the fetch lives behind Cloudflare
# and may not have a fresh snapshot every run.
nycc_created = 0
nycc_updated = 0
nycc_skipped_unmatched = 0
nycc_cache_present = os.path.exists(NYCC_CACHE_PATH)
if nycc_cache_present:
    with open(NYCC_CACHE_PATH) as f:
        nycc_data = json.load(f) or {}
    rides = nycc_data.get('rides') or []
    for rec in rides:
        date_str = rec.get('date')
        if not date_str or date_str < TODAY:
            continue
        name = rec.get('title') or 'NYCC Group Ride'
        leader = rec.get('leader') or ''
        eid = f"nycc-{date_str}-{slugify(name)}-{slugify(leader)}"
        api_event_ids.add(eid)
        location = rec.get('location') or ''
        all_places = match_places(location)
        if not all_places:
            nycc_skipped_unmatched += 1
            unmatched_locs.add(location)
            continue
        place = all_places[0]
        time_str = rec.get('time') or '08:00'
        end_time_str = rec.get('end_time') or ''  # NYCC rarely publishes
        pace = rec.get('pace') or ''
        mph = rec.get('mph')
        distance = rec.get('distance') or ''
        source_url = rec.get('source_url') or 'https://nycc.org/upcoming-rides'
        description = rec.get('description') or (
            f"NYCC {pace} group ride led by {leader}. {distance}, departing from {location}." if leader
            else f"NYCC {pace} group ride. {distance}, departing from {location}."
        )
        description = re.sub(r'\s+', ' ', description).strip()

        # Tag set: every NYCC ride gets nycc/cycling/group-ride. SIG/STS based
        # on pace string. Affects-loop on 5–9 AM start times.
        tag_slugs = {'nycc', 'cycling', 'group-ride'}
        if pace.upper().startswith('SIG'):
            tag_slugs.add('sig')
        if pace.upper().startswith('STS'):
            tag_slugs.add('sts')
        try:
            hh = int(time_str.split(':')[0])
            if 5 <= hh <= 8:
                tag_slugs.add('affects-loop')
        except Exception:
            pass
        tag_list = sorted({
            TAG_DISPLAY.get(s, s.replace('-', ' ').title())
            for s in tag_slugs
        })
        cat = 'runs-races'  # closest existing category; "Group Ride" event_type carries the distinction
        image = get_image(cat, location, tag_list)
        event_type = 'Group Ride'

        key = (eid, date_str)
        api_keys.add(key)
        is_new = key not in existing_by_key

        date_dt = datetime.strptime(date_str, '%Y-%m-%d')
        lines = []
        lines.append('---')
        lines.append('title: "' + yaml_safe(name) + '"')
        lines.append('date: ' + date_str)
        lines.append('time: "' + time_str + '"')
        if end_time_str:
            lines.append('end_time: "' + end_time_str + '"')
        lines.append('location: "' + yaml_safe(location) + '"')
        lines.append('place: "' + yaml_safe(place['name']) + '"')
        lines.append('place_category: "' + place['category'] + '"')
        if len(all_places) > 1:
            lines.append('places:')
            for p in all_places:
                lines.append('  - "' + yaml_safe(p['name']) + '"')
            lines.append('place_categories:')
            for p in all_places:
                lines.append('  - "' + p['category'] + '"')
        lines.append('image: "' + image + '"')
        lines.append('description: "' + yaml_safe(description) + '"')
        lines.append('event_id: "' + eid + '"')
        lines.append('event_type: "' + event_type + '"')
        lines.append('event_borough: "Manhattan"')
        lines.append('source: "nycc.org"')
        lines.append('source_url: "' + yaml_safe(source_url) + '"')
        if leader:
            lines.append('leader: "' + yaml_safe(leader) + '"')
        if pace:
            lines.append('pace: "' + yaml_safe(pace) + '"')
        if mph:
            lines.append('mph: ' + str(mph))
        if distance:
            lines.append('distance: "' + yaml_safe(distance) + '"')
        if 'affects-loop' in tag_slugs:
            lines.append('affects_loop: true')
        lines.append('tags:')
        for tag in tag_list:
            lines.append('  - "' + yaml_safe(tag) + '"')
        lines.append('---')
        lines.append('')
        lines.append(description)
        lines.append('')
        lines.append('## Ride Details')
        lines.append('')
        lines.append('- **Date:** ' + date_dt.strftime('%A, %B %-d, %Y'))
        lines.append('- **Start time:** ' + time_str)
        lines.append('- **Meet-up:** ' + location + ', Central Park')
        if leader:
            lines.append('- **Leader:** ' + leader)
        if pace:
            lines.append('- **Pace:** ' + pace)
        if distance:
            lines.append('- **Distance:** ' + distance)
        lines.append('')

        new_content = '\n'.join(lines)

        if is_new:
            base_slug = slugify(name) + '-' + date_str
            slug_counts[base_slug] += 1
            slug = base_slug if slug_counts[base_slug] == 1 else base_slug + '-' + str(slug_counts[base_slug])
            filepath = os.path.join(EVENTS_DIR, slug + '.md')
            with open(filepath, 'w') as f:
                f.write(new_content)
            nycc_created += 1
        else:
            existing_files = existing_by_key[key]
            keeper = existing_files[0]
            if keeper['content'] != new_content:
                with open(keeper['path'], 'w') as f:
                    f.write(new_content)
                nycc_updated += 1
            for dup in existing_files[1:]:
                try:
                    os.remove(dup['path'])
                except FileNotFoundError:
                    pass


# ── Helper for the new (NYC Parks / SummerStage / Naumburg) sources ───
def _write_event_md(eid, name, date_str, time_str, end_time_str, location,
                    description, event_type, source, source_url, image,
                    extra_fm=None, tag_slugs=None, body_extra=None):
    """Render a Markdown event file using the existing places-vocabulary +
    tagging conventions. Returns ('created'|'updated'|'unchanged', filepath).
    `extra_fm` is an ordered list of (key, value) tuples appended to the
    front matter. `tag_slugs` is a set of slug-form tags; falls back to
    get_tags() if None. `body_extra` is a list of extra markdown lines
    appended after the standard body."""
    if date_str < TODAY:
        return ('past', None)
    api_event_ids.add(eid)
    all_places = match_places(location)
    if not all_places:
        unmatched_locs.add(location)
        return ('unmatched', None)
    place = all_places[0]
    cat = categorize(name, event_type, all_places)
    if tag_slugs is None:
        tag_slugs = set()
        for t in get_tags(name, event_type, cat, all_places):
            tag_slugs.add(slugify(t))
    elif occupies_loop(all_places):
        # Caller supplied its own tags, but the permit is sited on a drive —
        # affects-loop is not the caller's to opt out of.
        tag_slugs = set(tag_slugs) | {'affects-loop', 'race'}
    tag_list = sorted({
        TAG_DISPLAY.get(s, s.replace('-', ' ').title())
        for s in tag_slugs
    })
    if not image:
        image = get_image(cat, location, tag_list)
    if not description:
        description = make_description(name, event_type, location)
    description = re.sub(r'\s+', ' ', description).strip()

    key = (eid, date_str)
    api_keys.add(key)
    is_new = key not in existing_by_key
    date_dt = datetime.strptime(date_str, '%Y-%m-%d')

    lines = ['---', f'title: "{yaml_safe(name)}"', f'date: {date_str}',
             f'time: "{time_str}"']
    if end_time_str:
        lines.append(f'end_time: "{end_time_str}"')
    lines.append(f'location: "{yaml_safe(location)}"')
    lines.append(f'place: "{yaml_safe(place["name"])}"')
    lines.append(f'place_category: "{place["category"]}"')
    if len(all_places) > 1:
        lines.append('places:')
        for p in all_places:
            lines.append(f'  - "{yaml_safe(p["name"])}"')
        lines.append('place_categories:')
        for p in all_places:
            lines.append(f'  - "{p["category"]}"')
    lines.append(f'image: "{image}"')
    lines.append(f'description: "{yaml_safe(description)}"')
    lines.append(f'event_id: "{eid}"')
    lines.append(f'event_type: "{event_type}"')
    lines.append('event_borough: "Manhattan"')
    lines.append(f'source: "{source}"')
    if source_url:
        lines.append(f'source_url: "{yaml_safe(source_url)}"')
    for k, v in (extra_fm or []):
        if v is None or v == '':
            continue
        if isinstance(v, bool):
            lines.append(f'{k}: {"true" if v else "false"}')
        elif isinstance(v, (int, float)):
            lines.append(f'{k}: {v}')
        else:
            lines.append(f'{k}: "{yaml_safe(str(v))}"')
    lines.append('tags:')
    for tag in tag_list:
        lines.append(f'  - "{yaml_safe(tag)}"')
    lines.append('---')
    lines.append('')
    lines.append(description)
    lines.append('')
    lines.append('## Event Details')
    lines.append('')
    lines.append(f'- **Event:** {name}')
    lines.append(f'- **Date:** {date_dt.strftime("%A, %B %-d, %Y")}')
    lines.append(f'- **Time:** {time_str}' + (f' – {end_time_str}' if end_time_str else ''))
    lines.append(f'- **Location:** {location}, Central Park')
    if source_url:
        lines.append(f'- **Official site:** {source_url}')
    if body_extra:
        lines.append('')
        lines.extend(body_extra)
    lines.append('')

    new_content = '\n'.join(lines)
    if is_new:
        base_slug = slugify(name) + '-' + date_str
        slug_counts[base_slug] += 1
        slug = base_slug if slug_counts[base_slug] == 1 else f'{base_slug}-{slug_counts[base_slug]}'
        filepath = os.path.join(EVENTS_DIR, slug + '.md')
        with open(filepath, 'w') as f:
            f.write(new_content)
        return ('created', filepath)
    existing_files = existing_by_key[key]
    keeper = existing_files[0]
    status = 'unchanged'
    if keeper['content'] != new_content:
        with open(keeper['path'], 'w') as f:
            f.write(new_content)
        status = 'updated'
    for dup in existing_files[1:]:
        try:
            os.remove(dup['path'])
        except FileNotFoundError:
            pass
    return (status, keeper['path'])


# ── Source 7: NYC Parks Department (nycparks-events.json) ─────────────
nycparks_created = nycparks_updated = nycparks_skipped = 0
nycparks_deduped = 0
_nycparks_seen = {}
if os.path.exists(NYCPARKS_CACHE_PATH):
    with open(NYCPARKS_CACHE_PATH) as f:
        nycparks_data = json.load(f)
    # nycgovparks.org sometimes lists one event at two URLs that differ only by
    # a trailing digit, e.g. .../birding-winter-waterfowl and
    # .../birding-winter-waterfowl1 (seen 2026-12-06). Our id is derived from
    # the URL path, so the (event_id, date) dedupe cannot see them as one and
    # both render.
    #
    # Deduping is scoped to THIS SOURCE and keyed on title+date+time+location
    # on purpose. The same key across the permit feed is NOT a duplicate: on
    # 2026-12-05 the catalog held four distinct "Celebration" permits at 13:00
    # and two distinct "Softball (Little League)" permits at 15:00 on
    # 2027-04-28 — different couples, different games, different permit ids. A
    # global rule on this key would have deleted twenty-odd real bookings.
    #
    # Sorted so the shortest id wins deterministically, which prefers the
    # clean URL over its trailing-digit twin and keeps re-runs idempotent.
    _nycparks_records = sorted(
        nycparks_data.get('events', []),
        key=lambda r: (len(str(r.get('id', ''))), str(r.get('id', ''))),
    )
    for rec in _nycparks_records:
        _dk = (re.sub(r'[^a-z0-9]', '', (rec.get('title') or '').lower()),
               (rec.get('start_date') or '')[:16],
               re.sub(r'[^a-z0-9]', '', (rec.get('location') or '').lower()))
        if _dk in _nycparks_seen:
            nycparks_deduped += 1
            print(f"  nycparks dedupe: {rec.get('id')} duplicates "
                  f"{_nycparks_seen[_dk]} — same title, start and location")
            for _k in [k for k in existing_by_key if k[0] == rec.get('id')]:
                for _info in existing_by_key.pop(_k):
                    if os.path.exists(_info['path']):
                        os.remove(_info['path'])
                        print(f"    removed {_info['fname']}")
            continue
        _nycparks_seen[_dk] = rec.get('id')
        start_iso = rec.get('start_date') or ''
        end_iso = rec.get('end_date') or ''
        if 'T' not in start_iso:
            nycparks_skipped += 1
            continue
        date_str, time_part = start_iso.split('T', 1)
        time_str = time_part[:5]
        end_time_str = end_iso.split('T', 1)[1][:5] if 'T' in end_iso else ''
        category = rec.get('category', '') or ''
        free = rec.get('free')
        tag_slugs = set()
        if free:
            tag_slugs.add('free')
        # Light category → tag mapping
        for piece in [s.strip().lower() for s in category.split(',') if s.strip()]:
            if piece in ('art', 'concerts', 'concert', 'music', 'film', 'theater',
                         'volunteer', 'nature', 'fitness', 'family', 'history',
                         'science', 'birds'):
                tag_slugs.add(piece if piece != 'concert' else 'music')
        # Always carry the NYC Parks origin tag
        tag_slugs.add('nyc-parks')
        result, _ = _write_event_md(
            eid=rec['id'],
            name=rec['title'],
            date_str=date_str,
            time_str=time_str,
            end_time_str=end_time_str,
            location=rec.get('location') or 'Central Park',
            description=f"{rec['title']} at {rec.get('location','Central Park')}. NYC Parks Department event{(' — '+category) if category else ''}.",
            event_type='NYC Parks Event',
            source='nycgovparks.org',
            source_url=rec.get('url'),
            image=None,
            tag_slugs=tag_slugs,
        )
        if result == 'created': nycparks_created += 1
        elif result == 'updated': nycparks_updated += 1
        elif result == 'unmatched': nycparks_skipped += 1


# ── Source 8: SummerStage (summerstage-events.json) ───────────────────
summerstage_created = summerstage_updated = summerstage_skipped = 0
if os.path.exists(SUMMERSTAGE_CACHE_PATH):
    with open(SUMMERSTAGE_CACHE_PATH) as f:
        ss_data = json.load(f)
    for rec in ss_data.get('events', []):
        start = (rec.get('start_date') or '').replace('T', ' ')
        if ' ' not in start:
            summerstage_skipped += 1
            continue
        date_str, time_part = start.split(' ', 1)
        time_str = time_part[:5]
        end_time_str = ''
        if rec.get('end_date'):
            end_part = rec['end_date'].replace('T', ' ').split(' ', 1)
            if len(end_part) == 2:
                end_time_str = end_part[1][:5]
        tag_slugs = set(rec.get('tags') or [])
        tag_slugs.add('summerstage')
        tag_slugs.add('music')
        tag_slugs.add('concerts-performances')
        if rec.get('cost') == '' or 'free' in (rec.get('cost') or '').lower():
            tag_slugs.add('free')
        location = rec.get('place_hint') or 'Rumsey Playfield'
        result, _ = _write_event_md(
            eid=rec['id'],
            name=rec['title'],
            date_str=date_str,
            time_str=time_str,
            end_time_str=end_time_str,
            location=location,
            description=(rec.get('description') or '')[:500],
            event_type='SummerStage Concert',
            source='cityparksfoundation.org',
            source_url=rec.get('url'),
            image=rec.get('image'),
            tag_slugs=tag_slugs,
            extra_fm=[('cost', rec.get('cost', ''))] if rec.get('cost') else None,
        )
        if result == 'created': summerstage_created += 1
        elif result == 'updated': summerstage_updated += 1
        elif result == 'unmatched': summerstage_skipped += 1


# ── Source 9: Naumburg Orchestral Concerts (naumburg-events.json) ─────
naumburg_created = naumburg_updated = naumburg_skipped = 0
if os.path.exists(NAUMBURG_CACHE_PATH):
    with open(NAUMBURG_CACHE_PATH) as f:
        nb_data = json.load(f)
    for rec in nb_data.get('events', []):
        date_str = rec.get('date')
        if not date_str:
            naumburg_skipped += 1
            continue
        # Parse "7:30 PM" -> "19:30"
        time_display = (rec.get('time_display') or '').strip()
        time_str = '19:30'  # historical default
        end_time_str = '21:00'
        if time_display:
            try:
                t = datetime.strptime(time_display.replace(' ', ' ').strip(), '%I:%M %p')
                time_str = t.strftime('%H:%M')
                end_time_str = (t.replace(hour=(t.hour+2) % 24)).strftime('%H:%M')
            except Exception:
                pass
        tag_slugs = {'music', 'concerts-performances', 'free', 'annual-tradition',
                     'classical', 'orchestra', 'naumburg'}
        result, _ = _write_event_md(
            eid=rec['id'],
            name=rec['title'],
            date_str=date_str,
            time_str=time_str,
            end_time_str=end_time_str,
            location='Naumburg Bandshell',
            description=f"{rec['title']} — free Naumburg Orchestral Concert at the Naumburg Bandshell. Part of the annual summer series (since 1905).",
            event_type='Naumburg Concert',
            source='naumburgconcerts.org',
            source_url=rec.get('url'),
            image=rec.get('image'),
            tag_slugs=tag_slugs,
        )
        if result == 'created': naumburg_created += 1
        elif result == 'updated': naumburg_updated += 1
        elif result == 'unmatched': naumburg_skipped += 1


# ── Source 3: Central Park Conservancy (central-park-conservancy-events.json) ──
# The Conservancy fetcher has written this cache for a long time but nothing
# ever read it, so no cpc- event ever reached _events/ (verified 2026-07-26:
# zero files with a cpc- event_id). This block ingests it.
#
# A Conservancy record is a *program*, not an occurrence: `event_instances`
# carries every scheduled date (the Iconic Views tour alone runs 17 of them).
# We expand one event file per instance; the (event_id, date) merge key keeps
# them distinct. Records with no instances and no startDate are evergreen
# self-guided tour pages — skipped, not events.
conservancy_created = conservancy_updated = conservancy_skipped = 0
conservancy_undated = 0
if os.path.exists(CONSERVANCY_CACHE_PATH):
    with open(CONSERVANCY_CACHE_PATH) as f:
        cpc_data = json.load(f)
    for rec in cpc_data.get('events', []):
        # Date first: an evergreen self-guided tour page with no schedule isn't
        # a missing-location problem, it just isn't an event.
        # `event_instances` is normally a list of instance objects, but the
        # Conservancy API sometimes returns a dict keyed by
        # "<instanceDate>-<instanceId>" holding those same objects as values.
        # One record in 62 arrived that way on 2026-11-14 ("How the Grinch Stole
        # Skate Night") and raised AttributeError here, which aborted the whole
        # merge at source 3 and left sources 3-8 unrun. Normalise both shapes.
        instances = rec.get('event_instances') or []
        if isinstance(instances, dict):
            instances = list(instances.values())
        stamps = [i.get('instanceDate') for i in instances if i.get('instanceDate')]
        if not stamps and rec.get('start_date'):
            stamps = [rec['start_date']]
        if not stamps:
            conservancy_undated += 1
            continue

        detail = rec.get('detail_page_data') or {}
        location = (detail.get('location_detail') or '').strip()
        if not location:
            conservancy_skipped += 1
            unmatched_locs.add(f'(conservancy, no location) {rec.get("title", "")}')
            continue

        is_tour = 'tour' in (rec.get('type') or '').lower()
        img = rec.get('image') or {}
        image = (img.get('schema_image') or img.get('og_image')
                 or img.get('thumbnail') or '')
        description = (detail.get('description_detail')
                       or re.sub(r'<[^>]+>', ' ', rec.get('summary') or ''))
        description = unescape(re.sub(r'\s+', ' ', description)).strip()

        tag_slugs = {'conservancy'}
        tag_slugs.add('tour' if is_tour else 'family-community')
        for t in (rec.get('tags') or []):
            if isinstance(t, str) and t.strip():
                tag_slugs.add(slugify(t))
        cost = (detail.get('cost') or '')
        if 'free' in cost.lower():
            tag_slugs.add('free')

        for stamp in stamps:
            # "2026-07-30T10:00:00-04:00" -> date + local start time
            date_str = stamp[:10]
            time_str = stamp[11:16] if len(stamp) >= 16 else '10:00'
            result, _ = _write_event_md(
                eid=f'cpc-{rec.get("id")}',
                name=rec.get('title') or '',
                date_str=date_str,
                time_str=time_str,
                end_time_str='',
                location=location,
                description=description[:500],
                event_type='Conservancy Tour' if is_tour else 'Conservancy Event',
                source='centralparknyc.org',
                source_url=rec.get('url'),
                image=image,
                tag_slugs=tag_slugs,
                extra_fm=[('cost', cost)] if cost else None,
            )
            if result == 'created': conservancy_created += 1
            elif result == 'updated': conservancy_updated += 1
            elif result == 'unmatched': conservancy_skipped += 1


# ── Source 4: centralpark.com community events (centralpark-com-events.json) ──
# Same story as the Conservancy block above: the fetcher has written this cache
# since May 2026 but nothing ever read it, so no cpcom- event ever reached
# _events/ (verified 2026-08-30: zero files with a cpcom- event_id).
#
# Most centralpark.com listings are EVERGREEN attractions, not occurrences —
# "Penguin Feedings at Central Park Zoo", "Yoga Classes", "Pickleball at
# Wollman Rink" carry no date, no schedule and no recurrence. Those are skipped
# and counted, exactly like the Conservancy's self-guided tour pages; inventing
# dates for them would be fabrication.
#
# What IS ingestable is a listing with a weekday `schedule` map (e.g. Birding
# Bob's Mon/Thu/Fri/Sat/Sun walks). Those expand weekly across CPCOM_HORIZON_DAYS
# from today. A `schedule` carrying only a "raw" key is site furniture, not a
# schedule — treated as undated.
CPCOM_HORIZON_DAYS = 56
CPCOM_WEEKDAYS = {'mondays': 0, 'tuesdays': 1, 'wednesdays': 2, 'thursdays': 3,
                  'fridays': 4, 'saturdays': 5, 'sundays': 6}

# centralpark.com tags its listings with its own folksonomy, which does NOT
# join this site's vocabulary — the personas filter on `Birds`, `Walk`, `Tour`,
# `Yoga`; centralpark.com says `Bird Watching`, `Walking Tours`, `Yoga Classes`.
# Passing the source tags straight through made Birding Bob's 41 walks
# invisible to the nature-lover and walker personas (caught 2026-08-30 while
# building the weekly briefs: neither persona's digest contained a single one).
# Source tags are kept as-is for fidelity; these add the canonical equivalents.
CPCOM_TAG_ALIASES = {
    'bird-watching': {'birds', 'nature'},
    'walking-tours': {'walk', 'tour'},
    'central-park-walking-tours': {'walk', 'tour'},
    'walks': {'walk'},
    'sightseeing-tours': {'tour'},
    'group-tours': {'tour'},
    'running': {'running'},
    'running-classes': {'running'},
    'running-fitness-tours': {'running', 'fitness'},
    'races': {'race', 'runs-races'},
    'yoga': {'yoga', 'wellness'},
    'yoga-classes': {'yoga', 'wellness'},
    'fitness': {'fitness', 'wellness'},
    'fitness-classes': {'fitness', 'wellness'},
    'wellness': {'wellness'},
    'free-events': {'free'},
    'family-activities': {'family'},
    'childrens-activities': {'family', 'youth'},
    'kids': {'family', 'youth'},
    'fishing': {'fishing', 'nature'},
    'catch-release-fishing': {'fishing', 'nature'},
    'pickleball': {'pickleball', 'sports'},
    'sports-recreation': {'sports'},
    'music': {'music'},
    'live-dj-sets': {'music'},
    'marionette-theatre': {'puppet', 'theater'},
    'roller-skating': {'skating'},
    'roller-dancing': {'skating'},
    'model-sailboats': {'model-yachting'},
}

cpcom_created = cpcom_updated = cpcom_skipped = 0
cpcom_undated = 0
if os.path.exists(CENTRALPARK_COM_CACHE_PATH):
    from datetime import timedelta
    with open(CENTRALPARK_COM_CACHE_PATH) as f:
        cpcom_data = json.load(f)
    # The fetcher writes a bare list; tolerate a dict wrapper too.
    cpcom_records = (cpcom_data if isinstance(cpcom_data, list)
                     else cpcom_data.get('events') or [])
    today_date = datetime.strptime(TODAY, '%Y-%m-%d').date()
    horizon_end = today_date + timedelta(days=CPCOM_HORIZON_DAYS)

    for rec in cpcom_records:
        schedule = rec.get('schedule') or {}
        if not isinstance(schedule, dict):
            schedule = {}
        day_slots = {k.lower(): v for k, v in schedule.items()
                     if k.lower() in CPCOM_WEEKDAYS and v}
        if not day_slots:
            # Evergreen attraction page — no schedule to expand.
            cpcom_undated += 1
            continue

        title = (rec.get('title') or '').strip()
        base_location = (rec.get('location') or '').strip()
        meeting_points = rec.get('meeting_points') or {}
        if not isinstance(meeting_points, dict):
            meeting_points = {}
        meeting_points = {k.lower(): v for k, v in meeting_points.items()}
        cost = (rec.get('cost') or '').strip()
        base_desc = unescape(re.sub(r'\s+', ' ',
                                    rec.get('description') or '')).strip()

        tag_slugs = {'centralpark-com'}
        for t in (rec.get('tags') or []):
            if isinstance(t, str) and t.strip():
                s = slugify(t)
                tag_slugs.add(s)
                tag_slugs |= CPCOM_TAG_ALIASES.get(s, set())
        if 'free' in cost.lower():
            tag_slugs.add('free')
        is_bird = 'bird' in title.lower() or 'bird-watching' in tag_slugs
        if is_bird:
            # A bird walk is a nature event whatever the source called it.
            tag_slugs |= {'birds', 'nature'}
        event_type = 'Bird Walk' if is_bird else 'Community Event'

        for day_key, slot in day_slots.items():
            weekday = CPCOM_WEEKDAYS[day_key]
            # "7:30 AM & 9:30 AM" -> 07:30, and keep the rest for the body.
            times = re.findall(r'(\d{1,2}):(\d{2})\s*([AaPp])\.?[Mm]', str(slot))
            if not times:
                cpcom_skipped += 1
                continue
            hh, mm, ap = times[0]
            hh = int(hh) % 12 + (12 if ap.lower() == 'p' else 0)
            time_str = f'{hh:02d}:{mm}'
            extra_times = [f'{int(h) % 12 + (12 if a.lower() == "p" else 0):02d}:{m}'
                           for h, m, a in times[1:]]
            # A parenthetical on the slot is a note, e.g. "(led by Ms. Deborah Allen)".
            slot_note = ''
            note_match = re.search(r'\(([^)]*)\)', str(slot))
            if note_match:
                slot_note = note_match.group(1).strip()

            # Meet point resolves the place. The raw string carries a
            # cross-street parenthetical that mis-matches the vocabulary
            # ("...along the East Drive" would claim East Drive and drag in the
            # affects-loop/race tags), so strip it before matching and fall
            # back to the listing's own location when nothing matches.
            meet_raw = (meeting_points.get(day_key) or '').strip()
            meet_clean = re.sub(r'\s*\([^)]*\)', '', meet_raw).strip()
            location = meet_clean if (meet_clean and match_places(meet_clean)) else base_location
            if not location:
                cpcom_skipped += 1
                unmatched_locs.add(f'(centralpark.com, no location) {title}')
                continue

            desc_bits = [base_desc] if base_desc else []
            if meet_raw:
                desc_bits.append(f'Meet at {meet_raw}.')
            if slot_note:
                desc_bits.append(f'{slot_note[0].upper()}{slot_note[1:]}.')
            description = ' '.join(desc_bits).strip()

            body_extra = []
            if extra_times:
                body_extra.append('- **Additional start times:** '
                                  + ', '.join(extra_times))
            if meet_raw:
                body_extra.append(f'- **Meeting point:** {meet_raw}')

            d = today_date
            while d.weekday() != weekday:
                d += timedelta(days=1)
            while d <= horizon_end:
                date_str = d.strftime('%Y-%m-%d')
                result, _ = _write_event_md(
                    eid=f'cpcom-{slugify(title)}-{day_key}',
                    name=title,
                    date_str=date_str,
                    time_str=time_str,
                    end_time_str='',
                    location=location,
                    description=description[:500],
                    event_type=event_type,
                    source='centralpark.com',
                    source_url=rec.get('url'),
                    image=rec.get('image_url') or None,
                    tag_slugs=tag_slugs,
                    extra_fm=[('cost', cost), ('meeting_point', meet_raw)],
                    body_extra=body_extra or None,
                )
                if result == 'created': cpcom_created += 1
                elif result == 'updated': cpcom_updated += 1
                elif result == 'unmatched': cpcom_skipped += 1
                d += timedelta(days=7)


# ── Source 10: Public Theater seasons (publictheater-seasons.yml) ─────
# Expand each season into one event per performance date, skipping dark days.
publictheater_created = publictheater_updated = publictheater_skipped = 0
publictheater_seasons_loaded = 0
DARK_WEEKDAYS = {'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3,
                 'friday': 4, 'saturday': 5, 'sunday': 6}
if os.path.exists(PUBLICTHEATER_SEASONS_PATH):
    with open(PUBLICTHEATER_SEASONS_PATH) as f:
        pt_data = yaml.safe_load(f) or {}
    from datetime import timedelta
    for season in (pt_data.get('seasons') or []):
        publictheater_seasons_loaded += 1
        first = season.get('first_preview')
        last = season.get('closing_night')
        if not first or not last:
            continue
        if isinstance(first, str): first = datetime.strptime(first, '%Y-%m-%d').date()
        if isinstance(last, str): last = datetime.strptime(last, '%Y-%m-%d').date()
        dark = {DARK_WEEKDAYS[d.lower()] for d in (season.get('dark_days') or [])}
        production = season.get('production') or 'Shakespeare in the Park'
        author = season.get('author') or 'William Shakespeare'
        director = season.get('director') or ''
        curtain = season.get('curtain') or '20:00'
        tag_slugs = {'shakespeare', 'theater', 'free', 'annual-tradition',
                     'concerts-performances'}
        for t in (season.get('tags') or []):
            tag_slugs.add(slugify(t) if not t[0].islower() else t)
        d = first
        while d <= last:
            if d.weekday() in dark:
                d += timedelta(days=1)
                continue
            date_str = d.strftime('%Y-%m-%d')
            eid = f"publictheater-{slugify(production)}-{date_str}"
            desc = (f"{production} by {author}" + (f", directed by {director}" if director else "") +
                    f", at the Delacorte Theater. Free Public Theater production; "
                    f"tickets via TodayTix lottery and the day-of standby line.")
            result, _ = _write_event_md(
                eid=eid,
                name=production,
                date_str=date_str,
                time_str=curtain,
                end_time_str='',
                location='Delacorte Theater',
                description=desc,
                event_type='Theater Production',
                source='publictheater.org',
                source_url=season.get('url'),
                image=None,
                tag_slugs=tag_slugs,
            )
            if result == 'created': publictheater_created += 1
            elif result == 'updated': publictheater_updated += 1
            elif result == 'unmatched': publictheater_skipped += 1
            d += timedelta(days=1)


# ── Source 11: NYC Bird Alliance recurring walks (birding-walks.yml) ──
# Each entry expands by weekday + cadence between season_start and season_end.
birding_created = birding_updated = birding_skipped = 0
birding_walks_loaded = 0
if os.path.exists(BIRDING_WALKS_PATH):
    with open(BIRDING_WALKS_PATH) as f:
        bw_data = yaml.safe_load(f) or {}
    from datetime import timedelta
    for walk in (bw_data.get('walks') or []):
        birding_walks_loaded += 1
        start = walk.get('season_start')
        end = walk.get('season_end')
        if not start or not end:
            continue
        if isinstance(start, str): start = datetime.strptime(start, '%Y-%m-%d').date()
        if isinstance(end, str): end = datetime.strptime(end, '%Y-%m-%d').date()
        weekday = walk.get('weekday')
        cadence = (walk.get('cadence') or 'weekly').lower()
        name = walk.get('name') or 'Bird Walk'
        leader = walk.get('leader') or 'NYC Bird Alliance staff'
        location = walk.get('place') or 'The Ramble'
        meet = walk.get('meet_location') or location
        time_str = walk.get('time') or '08:00'
        end_time_str = walk.get('end_time') or ''
        cost = walk.get('cost') or ''
        tag_slugs = {'birds', 'nature', 'nyc-bird-alliance'}
        if 'free' in (cost or '').lower():
            tag_slugs.add('free')
        for t in (walk.get('tags') or []):
            tag_slugs.add(slugify(t) if not t[0].islower() else t)
        # Iterate dates
        step = 7 if cadence == 'weekly' else (14 if cadence == 'biweekly' else None)
        d = start
        # advance to the next matching weekday
        if weekday is not None:
            while d <= end and d.weekday() != int(weekday):
                d += timedelta(days=1)
        while d <= end:
            date_str = d.strftime('%Y-%m-%d')
            eid = f"birding-{slugify(name)}-{date_str}"
            desc = (f"{name} led by {leader}. Meet at {meet}. "
                    f"Hosted by NYC Bird Alliance.")
            result, _ = _write_event_md(
                eid=eid,
                name=name,
                date_str=date_str,
                time_str=time_str,
                end_time_str=end_time_str,
                location=location,
                description=desc,
                event_type='Bird Walk',
                source='nycbirdalliance.org',
                source_url=walk.get('url'),
                image=None,
                tag_slugs=tag_slugs,
                extra_fm=[('leader', leader), ('cost', cost)],
            )
            if result == 'created': birding_created += 1
            elif result == 'updated': birding_updated += 1
            elif result == 'unmatched': birding_skipped += 1
            if cadence == 'monthly':
                # advance ~30 days then snap to weekday
                d += timedelta(days=28)
                while d.weekday() != int(weekday) and d <= end:
                    d += timedelta(days=1)
            elif step:
                d += timedelta(days=step)
            else:
                break


# Clean titles + backfill missing descriptions in events left alone
# (file not matched by an API record).
title_only_cleaned = 0
description_backfilled = 0
left_alone_count = 0
for key, files in existing_by_key.items():
    if key in api_keys:
        continue
    left_alone_count += len(files)
    for info in files:
        content = info['content']
        changed = False

        title_match = re.search(r'^title:\s*"(.+?)"', content, re.MULTILINE)
        if title_match:
            raw_title = title_match.group(1).replace('\\"', '"')
            cleaned = clean_title(raw_title)
            if cleaned != raw_title:
                content = re.sub(
                    r'^title:\s*".*?"',
                    'title: "' + yaml_safe(cleaned) + '"',
                    content,
                    count=1,
                    flags=re.MULTILINE,
                )
                title_only_cleaned += 1
                changed = True
        else:
            cleaned = None

        # Backfill description if absent or empty.
        # Source priority: existing front matter location/title/event_type.
        desc_match = re.search(r'^description:\s*"(.*?)"\s*$', content, re.MULTILINE)
        if not desc_match or not desc_match.group(1).strip():
            current_title = (cleaned
                             or (title_match.group(1).replace('\\"', '"') if title_match else 'Event'))
            loc_match = re.search(r'^location:\s*"(.*?)"', content, re.MULTILINE)
            et_match = re.search(r'^event_type:\s*"(.*?)"', content, re.MULTILINE)
            location_str = loc_match.group(1) if loc_match else 'Central Park'
            event_type_str = et_match.group(1) if et_match else ''
            new_desc = make_description(current_title, event_type_str, location_str)
            new_desc_line = 'description: "' + yaml_safe(new_desc) + '"'
            if desc_match:
                content = re.sub(
                    r'^description:\s*".*?"\s*$',
                    new_desc_line,
                    content,
                    count=1,
                    flags=re.MULTILINE,
                )
            else:
                # Insert after location (or before category) inside front matter.
                if loc_match:
                    insert_at = content.find('\n', loc_match.end()) + 1
                    content = content[:insert_at] + new_desc_line + '\n' + content[insert_at:]
                else:
                    # Last resort: insert just before the closing `---`
                    content = re.sub(
                        r'(\n---\s*\n)',
                        '\n' + new_desc_line + r'\1',
                        content,
                        count=1,
                    )
            description_backfilled += 1
            changed = True

        if changed:
            with open(info['path'], 'w') as f:
                f.write(content)


# ── Orphan sweep: drop events whose source record has disappeared ──────
#
# When a cache-backed source stops listing an event, the file it created was
# never removed. The unmatched path above only cleans titles, so anything that
# vanished upstream persisted here forever. Found 2026-12-05: nycgovparks had
# listed "Birding: Winter Waterfowl" at two URLs differing by a trailing digit,
# then dropped the un-suffixed one, and its event file sat on the live site as
# a phantom duplicate.
#
# This deletes files, so it is deliberately hard to make it misfire:
#
#  - Only CACHE-BACKED sources are swept, and only when that cache parsed and
#    is non-empty. A missing, unreadable or empty cache skips its source
#    entirely rather than reading as "everything was removed upstream".
#    publictheater.org and nycbirdalliance.org are excluded outright: both are
#    unconfigured most of the year, so an empty season is normal for them.
#  - Permit-sourced files (no `source:` field) are never touched. The permit
#    feed truncates recurring permits at a ~31-day horizon, so "absent from the
#    feed" there does not mean "cancelled".
#  - Only FUTURE files are considered. Past ones are already purged, and
#    restricting to the future keeps the blast radius to what readers can see.
#  - A per-source cap. Genuine upstream removals are a trickle; a cache that
#    silently shrank looks like a flood. Above the cap the source is REFUSED
#    and reported, deleting nothing, because that is a cache bug and not news.
#
# Pass --no-sweep to skip it.
SWEEP_ENABLED = '--no-sweep' not in sys.argv


def _cpcom_prefixes():
    """centralpark.com ids are cpcom-{slug(title)}-{day_key}, and the cache
    carries no id at all. Match on the title-slug prefix: a single date going
    away from a recurring series should NOT delete it, but the whole event
    disappearing from the feed should."""
    out = set()
    if not os.path.exists(CENTRALPARK_COM_CACHE_PATH):
        return out
    try:
        with open(CENTRALPARK_COM_CACHE_PATH) as fh:
            data = json.load(fh)
    except Exception:
        return out
    recs = data.get('events', data) if isinstance(data, dict) else data
    for r in (recs or []):
        t = (r or {}).get('title')
        if t:
            out.add('cpcom-' + slugify(t))
    return out


def _cache_ids(path, prefix=''):
    if not os.path.exists(path):
        return None
    try:
        with open(path) as fh:
            data = json.load(fh)
    except Exception:
        return None
    recs = data.get('events', data) if isinstance(data, dict) else data
    if isinstance(recs, dict):
        recs = list(recs.values())
    if not recs:
        return None
    ids = {f"{prefix}{r['id']}" for r in recs if isinstance(r, dict) and r.get('id') is not None}
    return ids or None


# source value on disk -> (exact id set, prefix set); either may be None
SWEEPABLE = {
    'nycgovparks.org':        (_cache_ids(NYCPARKS_CACHE_PATH), None),
    'centralparknyc.org':     (_cache_ids(CONSERVANCY_CACHE_PATH, 'cpc-'), None),
    'cityparksfoundation.org': (_cache_ids(SUMMERSTAGE_CACHE_PATH), None),
    'naumburgconcerts.org':   (_cache_ids(NAUMBURG_CACHE_PATH), None),
    'centralpark.com':        (None, _cpcom_prefixes()),
}

sweep_deleted = 0
sweep_refused = []
if SWEEP_ENABLED:
    by_source = defaultdict(list)
    for fname in sorted(os.listdir(EVENTS_DIR)):
        if not fname.endswith('.md'):
            continue
        path = os.path.join(EVENTS_DIR, fname)
        content = open(path).read()
        m_src = re.search(r'^source:\s*"(.*?)"', content, re.M)
        if not m_src or m_src.group(1) not in SWEEPABLE:
            continue
        m_date = re.search(r'^date:\s*(\S+)', content, re.M)
        if not m_date or m_date.group(1) < TODAY:
            continue
        m_eid = re.search(r'^event_id:\s*"(.*?)"', content, re.M)
        if not m_eid:
            continue
        by_source[m_src.group(1)].append((fname, path, m_eid.group(1)))

    for src, files in sorted(by_source.items()):
        exact, prefixes = SWEEPABLE[src]
        if exact is None and not prefixes:
            print(f"  sweep: SKIPPING {src} — cache missing, unreadable or empty")
            continue
        gone = []
        for fname, path, eid in files:
            if exact is not None:
                if eid not in exact:
                    gone.append((fname, path, eid))
            else:
                if not any(eid.startswith(p) for p in prefixes):
                    gone.append((fname, path, eid))
        if not gone:
            continue
        cap = max(3, int(len(files) * 0.30))
        if len(gone) > cap:
            sweep_refused.append((src, len(gone), len(files), cap))
            print(f"  sweep: REFUSED {src} — {len(gone)} of {len(files)} future files "
                  f"look orphaned, over the cap of {cap}. That is a cache problem, "
                  f"not {len(gone)} cancellations. Deleting nothing for this source.")
            continue
        for fname, path, eid in gone:
            os.remove(path)
            sweep_deleted += 1
            print(f"  sweep: removed {fname} — {src} no longer lists {eid[:60]}")

print(f"\nMerge results:")
print(f"  Created (new events): {created}")
print(f"  Updated (existing events refreshed): {updated}")
if not SWEEP_ENABLED:
    print(f"  Orphan sweep: SKIPPED (--no-sweep)")
elif sweep_deleted or sweep_refused:
    print(f"  Orphan sweep: {sweep_deleted} deleted"
          + (f", {len(sweep_refused)} source(s) REFUSED over cap" if sweep_refused else ""))
print(f"  Total API events processed: {len(latest)}")
print(f"  Files not in API: {title_only_cleaned} titles cleaned, {description_backfilled} descriptions backfilled, {left_alone_count} files visited")
print(f"  Skipped (location unmatched): {skipped_unmatched}")
print(f"  Skipped (invalid data): {skipped_invalid}")
print(f"  Skipped (past date): {skipped_past}")
print(f"\nCharity walks (charity-walks.yml):")
print(f"  Created: {charity_created}, Updated: {charity_updated}")
print(f"  Permits superseded by a curated entry: {superseded_skipped}")
print(f"  Skipped (no date for {current_year}): {charity_skipped_no_date}")
print(f"  Skipped (location unmatched): {charity_skipped_unmatched}")
print(f"\nNYCC group rides (nycc-rides.json):")
if not nycc_cache_present:
    print(f"  Cache missing at {NYCC_CACHE_PATH} — run the fetch step before merging.")
else:
    print(f"  Created: {nycc_created}, Updated: {nycc_updated}")
    print(f"  Skipped (location unmatched): {nycc_skipped_unmatched}")

print(f"\nNYC Parks Dept (nycparks-events.json):")
if os.path.exists(NYCPARKS_CACHE_PATH):
    print(f"  Created: {nycparks_created}, Updated: {nycparks_updated}, Skipped: {nycparks_skipped}")
    if nycparks_deduped:
        print(f"  Deduped (same event listed at two nycgovparks URLs): {nycparks_deduped}")
else:
    print(f"  Cache missing — run fetch_nycparks_events.py before merging.")

print(f"\nSummerStage (summerstage-events.json):")
if os.path.exists(SUMMERSTAGE_CACHE_PATH):
    print(f"  Created: {summerstage_created}, Updated: {summerstage_updated}, Skipped: {summerstage_skipped}")
else:
    print(f"  Cache missing — run fetch_summerstage_events.py before merging.")

print(f"\nNaumburg Concerts (naumburg-events.json):")
if os.path.exists(NAUMBURG_CACHE_PATH):
    print(f"  Created: {naumburg_created}, Updated: {naumburg_updated}, Skipped: {naumburg_skipped}")
else:
    print(f"  Cache missing — run fetch_naumburg_concerts.py before merging.")

print(f"\nCentral Park Conservancy (central-park-conservancy-events.json):")
if os.path.exists(CONSERVANCY_CACHE_PATH):
    print(f"  Created: {conservancy_created}, Updated: {conservancy_updated}, Skipped: {conservancy_skipped}")
    print(f"  Skipped (no scheduled dates — evergreen self-guided tour pages): {conservancy_undated}")
else:
    print(f"  Cache missing — run fetch_conservancy_events.py before merging.")

print(f"\ncentralpark.com (centralpark-com-events.json):")
if os.path.exists(CENTRALPARK_COM_CACHE_PATH):
    print(f"  Created: {cpcom_created}, Updated: {cpcom_updated}, Skipped: {cpcom_skipped}")
    print(f"  Skipped (evergreen attraction pages — no date, no schedule): {cpcom_undated}")
else:
    print(f"  Cache missing — run fetch_centralpark_com_events.py before merging.")

print(f"\nPublic Theater (publictheater-seasons.yml):")
if publictheater_seasons_loaded == 0:
    print(f"  No seasons configured. Edit publictheater-seasons.yml when the next season is announced.")
else:
    print(f"  Seasons: {publictheater_seasons_loaded}, Created: {publictheater_created}, Updated: {publictheater_updated}")

print(f"\nNYC Bird Alliance walks (birding-walks.yml):")
if birding_walks_loaded == 0:
    print(f"  No walks configured. Edit birding-walks.yml when the season schedule is published.")
else:
    print(f"  Walks: {birding_walks_loaded}, Created: {birding_created}, Updated: {birding_updated}")
if unmatched_locs:
    print(f"\n  Unmatched locations:")
    for loc in sorted(unmatched_locs):
        print(f"    {loc}")


# Final breakdown
from collections import Counter
cats = Counter()
total = 0
for fname in os.listdir(EVENTS_DIR):
    if not fname.endswith('.md'): continue
    total += 1
    with open(os.path.join(EVENTS_DIR, fname)) as f:
        for line in f:
            m = re.match(r'^category:\s*"(.+?)"', line)
            if m:
                cats[m.group(1)] += 1
                break

print(f"\nTotal events in _events/: {total}")
print(f"By category:")
for cat, count in sorted(cats.items(), key=lambda x: -x[1]):
    print(f"  {cat}: {count}")
