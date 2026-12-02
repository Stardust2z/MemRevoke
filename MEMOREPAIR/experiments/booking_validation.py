"""Fail-closed validation of booking facts in English travel briefs."""
import re
import unicodedata

VALIDATOR = "booking-bindings/1"
ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
CARDINALS = "one two three four five six seven eight nine ten".split()
DAY = re.compile(r"\b(?:on\s+)?(?:the\s+)?(?:day\s+(\d+|" + "|".join(CARDINALS)
                 + r")|(" + "|".join(ORDINALS) + r")[- ]day)\b")
# Hide literal place names first. A place name may itself contain a day,
# a traveller's name, or punctuation such as a period or an exclamation mark.
MARK = "\ue000"
LEAD = (r"(?:(?:additionally|meanwhile|(?:later )?in the (?:morning|afternoon|evening)|later(?: in the day)?|"
        r"afterwards?|(?:after|following) (?:breakfast|lunch|dinner|the meal|their stay))"
        r"\s*,?\s+)?")
MODAL = r"(?:(?:will|is scheduled to|are scheduled to)\s+)?(?:(?:both|also|then)\s+)*"
MEAL = (r"(?:(?:start (?:their|the) (?:morning|day|itinerary) with|"
        r"have|has|enjoy|enjoys|eat|eats|is having|are having)\s+)?"
        r"(?P<meal>breakfast|lunch|dinner)"
        r"(?:\s+(?:together|earlier(?: in the day)?|(?:on )?the same day|(?:that|the same) morning))?\s+at")
STAY = (r"(?:stay|stays|is staying|are staying|be accommodated|"
        r"have (?:their|his|her) accommodation|has accommodation|have accommodation)"
        r"\s+at(?:\s+the accommodation)?")
BOOKING = re.compile(rf"{MODAL}(?:{MEAL}|{STAY})\s+{MARK}(?P<index>\d+){MARK}"
                     r"(?:\s+(?:together|later in the day|for their respective bookings))?")
PEOPLE_SEPARATOR = r"(?:,\s*(?:and\s+)?|\s+and\s+)"


def folded(text):
    text = unicodedata.normalize("NFKC", text).casefold().translate(
        str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'}))
    return re.sub(r"[ \t]+\(", "(", text)


def mask_venues(text, venues):
    # Accept unambiguous "venue in City, State" for the source spelling
    # "venue, City(State)". Retain the complete location in either spelling.
    aliases = {v: v for v in venues}
    for name in venues:
        match = re.fullmatch(r"(.+), ([^,()]+)\(([^()]+)\)", name)
        if match:
            alias = "{} in {}, {}".format(*match.groups())
            if alias not in venues:
                aliases[alias] = name if aliases.get(alias, name) == name else None
    labels = "|".join(re.escape(v) for v in sorted(aliases, key=lambda s: (-len(s), s)))
    pattern = re.compile(rf'"(?P<quoted>[^"\n]+)"|(?<!\w)(?P<bare>{labels})(?!\w)')
    indices = {v: i for i, v in enumerate(venues)}

    def token(match):
        literal = match["quoted"] or match["bare"]
        place = aliases.get(literal) or literal
        if place not in indices:
            indices[place] = len(venues)
            venues.append(place)
        return f"{MARK}{indices[place]}{MARK}"

    return pattern.sub(token, text)


def booking_errors(text, rows):
    """Each asserted booking must be supported, and every required booking asserted."""
    if not isinstance(text, str) or not text.strip() or not rows or MARK in text:
        return ["empty or unsupported input"]
    expected = {(folded(r["person"]), int(r["day"]), folded(r["activity"]), folded(r["venue"]))
                for r in rows}
    venues = sorted({v for _, _, _, v in expected}, key=lambda v: (-len(v), v))
    masked = mask_venues(folded(text), venues)
    # Split "A eats at X and B eats at Y", but retain the subjects in "A and B eat at X".
    masked = re.sub(rf"({MARK}\d+{MARK}),?\s+(?:and|while|whereas)\s+", r"\1; ", masked)
    people = "|".join(re.escape(p) for p in sorted({r[0] for r in expected}, key=lambda p: (-len(p), p)))
    subject = re.compile(rf"{LEAD}(?P<people>(?:{people})(?:{PEOPLE_SEPARATOR}(?:{people}))*)\s+")
    observed = set()
    day = None
    for clause in re.split(r"[.;!\n]+", masked):
        clause = " ".join(clause.split())
        if not clause:
            continue
        days = list(DAY.finditer(clause))
        if len(days) > 1:
            return ["ambiguous day in booking statement"]
        if days:
            match = days[0]
            cardinal, ordinal = match.groups()
            if ordinal:
                day = ORDINALS.index(ordinal) + 1
            else:
                day = int(cardinal) if cardinal.isdecimal() else CARDINALS.index(cardinal) + 1
            clause = " ".join((clause[:match.start()] + " " + clause[match.end():]).strip(" ,").split())
        if day is None:
            return ["booking statement has no established day"]
        actors = subject.match(clause)
        predicate = BOOKING.fullmatch(clause[actors.end():]) if actors else None
        if not predicate:
            original = re.sub(rf"{MARK}(\d+){MARK}", lambda m: venues[int(m[1])], clause)
            return ["unrecognized or unverified booking statement: " + original]
        activity = predicate["meal"] or "accommodation"
        place = venues[int(predicate["index"])]
        for actor in re.split(PEOPLE_SEPARATOR, actors["people"]):
            fact = (actor, day, activity, place)
            if fact not in expected:
                return [f"unsupported booking: {fact!r}"]
            observed.add(fact)
    return [f"missing booking: {fact!r}" for fact in sorted(expected - observed)]
