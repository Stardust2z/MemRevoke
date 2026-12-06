"""Fail-closed validation of booking facts in English travel briefs."""
import re
import unicodedata

VALIDATOR = "booking-bindings/4"
ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
CARDINALS = "one two three four five six seven eight nine ten".split()
DAY = re.compile(r"\b(?:on\s+)?(?:the\s+)?(?:day\s+(\d+|" + "|".join(CARDINALS)
                 + r")|(" + "|".join(ORDINALS) + r")[- ]day|(final|last) day)\b")
# Hide literal place names first. A place name may itself contain a day,
# a traveller's name, or punctuation such as a period or an exclamation mark.
MARK = "\ue000"
SAME_DAY = r"(?:on )?the same day"
MEALTIMES = ("breakfast", "lunch", "dinner")
MEAL_NAME = "|".join(MEALTIMES)
LEAD = (rf"(?:(?:{SAME_DAY}|additionally|meanwhile|"
        r"(?:later )?(?:in the |that )(?:morning|afternoon|evening)|later(?: in the day)?|"
        r"afterwards?|(?:after|following) (?:breakfast|lunch|dinner|the meal|their stay))"
        r"\s*,?\s+)?")
MODAL = r"(?:(?:will|is scheduled to|are scheduled to)\s+)?(?:(?:both|also|then)\s+)*"
MEAL = (r"(?:(?:starts? (?:their|his|her|the) (?:morning|day|itinerary) with|"
        r"have|has|enjoy|enjoys|eat|eats|is having|are having|"
        r"(?:is|are|be) (?:all )?booked for)\s+)?"
        r"(?:(?:an earlier meal|a meal),\s+)?"
        rf"(?:a\s+)?(?P<meal>{MEAL_NAME})(?:\s+(?:booking|reservation))?,?"
        rf"(?:\s+(?:together|earlier(?: in the day)?|{SAME_DAY}|(?:that|the same) morning))?\s+at")
STAY = (r"(?:stay|stays|is staying|are staying|be staying|be accommodated|"
        r"have (?:their|his|her) accommodation|has accommodation|have accommodation)"
        r"\s+at(?:\s+the(?: accommodation)?)?")
TAIL = rf"(?:\s+(?:together|later in the day|for their respective bookings|{SAME_DAY}))?"
BOOKING = re.compile(rf"{MODAL}(?:{MEAL}|(?P<stay>{STAY})|(?:eat|dine|have an early start) at)"
                     rf"\s+{MARK}(?P<index>\d+){MARK}{TAIL}"
                     r"(?:\s+for (?P<stay_owner>his|her|their) accommodation needs)?"
                     rf"(?:,?\s+before (?:the |their )?(?P<before>{MEAL_NAME})(?: booking)?)?")
PEOPLE_SEPARATOR = r"(?:,\s*(?:and\s+)?|\s+and\s+)"
# Only this bounded overview grammar is supported; unknown prose is not skipped.
OVERVIEW = re.compile(r"(?P<amount>several|multiple|the) (?:participants|travellers|travelers) "
                      r"have (?:scheduled activities|scheduled bookings|activities scheduled|bookings scheduled) "
                      r"at (?:specific )?(?:venues|locations)")


def folded(text):
    text = unicodedata.normalize("NFKC", text).casefold().translate(
        str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'}))
    return re.sub(r"[ \t]+\(", "(", text)


def mask_venues(text, venues):
    # Resolve only complete labels. Short names, other cities, and ambiguous
    # paraphrases must not resolve to a booking just because it is in scope.
    canonical = set(venues)
    aliases = {v: v for v in venues}
    for name in venues:
        match = re.fullmatch(r"(.+), ([^,()]+)(?:\(([^()]+)\))?", name)
        variants = []
        if match:
            base, city, state = match.groups()
            location = f"{city}, {state}" if state else city
            variants.extend((f"{base} in {location}", f'"{base}" in {location}'))
        if " / " in name:
            base, detail = name.split(" / ", 1)
            variants.append(f'"{base}" / {detail}')
        for alias in variants:
            aliases[alias] = name if aliases.get(alias, name) == name else None
    labels = "|".join(re.escape(v) for v in sorted(aliases, key=lambda s: (-len(s), s)))
    pattern = re.compile(rf'(?<!\w)(?P<bare>{labels})(?!\w)|"(?P<quoted>[^"\n]+)"')
    indices = {v: i for i, v in enumerate(venues)}

    def token(match):
        literal = match["quoted"] or match["bare"]
        place = literal if match["quoted"] and literal in canonical else aliases.get(literal, literal)
        if place is None:
            # An alias can itself be a different canonical label.
            return match[0]
        if place not in indices:
            indices[place] = len(venues)
            venues.append(place)
        return f"{MARK}{indices[place]}{MARK}"

    return pattern.sub(token, text)


def booking_errors(text, rows, *, itinerary_days=()):
    """Check booking bindings. Relative final days require the full itinerary's days."""
    if not isinstance(text, str) or not text.strip() or not rows or MARK in text:
        return ["empty or unsupported input"]
    expected = {(folded(r["person"]), int(r["day"]), folded(r["activity"]), folded(r["venue"]))
                for r in rows}
    venues = sorted({v for _, _, _, v in expected}, key=lambda v: (-len(v), v))
    masked = mask_venues(folded(text), venues)
    # Split "A eats at X and B eats at Y", but retain the subjects in "A and B eat at X".
    masked = re.sub(rf"({MARK}\d+{MARK}{TAIL}),?\s+(?:and|while|whereas)\s+", r"\1; ", masked)
    known_people = {r[0] for r in expected}
    people = "|".join(re.escape(p) for p in sorted(known_people, key=lambda p: (-len(p), p)))
    subject = re.compile(rf"{LEAD}(?:for (?P<topic>{MEAL_NAME}),\s+)?"
                         rf"(?:(?P<people>(?:{people})(?:{PEOPLE_SEPARATOR}(?:{people}))*)|"
                         r"(?P<pronoun>he|she))\s+")
    observed = set()
    day = None
    previous_actors = None
    for clause in re.split(r"[.;!\n]+", masked):
        clause = " ".join(clause.split())
        if not clause:
            continue
        days = list(DAY.finditer(clause))
        if len(days) > 1:
            return ["ambiguous day in booking statement"]
        previous_day = day
        if days:
            match = days[0]
            cardinal, ordinal, final_day = match.groups()
            if final_day:
                if not itinerary_days:
                    return ["final-day reference needs the full itinerary"]
                day = max(itinerary_days)
            elif ordinal:
                day = ORDINALS.index(ordinal) + 1
            else:
                day = int(cardinal) if cardinal.isdecimal() else CARDINALS.index(cardinal) + 1
            clause = " ".join((clause[:match.start()] + " " + clause[match.end():]).strip(" ,").split())
        if re.search(rf"\b{SAME_DAY}\b", clause) and day != previous_day and previous_day is not None:
            return ["conflicting same-day reference"]
        overview = OVERVIEW.fullmatch(clause)
        if overview:
            # An undated opening describes the whole input. Once a day is
            # established, an overview must be supported on that day.
            scope = [r for r in expected if day is None or r[1] == day]
            minimum_people = 3 if overview["amount"] == "several" else 2
            if len({r[0] for r in scope}) < minimum_people or len({r[3] for r in scope}) < 2:
                return ["unsupported itinerary overview: participant or venue count"]
            # Overview prose never contributes a concrete booking to observed.
            previous_actors = None
            continue
        if day is None:
            return ["booking statement has no established day"]
        actors = subject.match(clause)
        predicate = BOOKING.fullmatch(clause[actors.end():]) if actors else None
        if not predicate:
            original = re.sub(rf"{MARK}(\d+){MARK}", lambda m: venues[int(m[1])], clause)
            return ["unrecognized or unverified booking statement: " + original]
        if actors["people"]:
            actor_names = re.split(PEOPLE_SEPARATOR, actors["people"])
        else:
            # Restrict pronouns to a single-traveller input and an adjacent,
            # same-day booking. Never infer identity from gender or venue.
            if len(known_people) != 1 or not previous_actors or len(previous_actors) != 1 or day != previous_day:
                return ["ambiguous or unestablished traveller pronoun"]
            actor_names = previous_actors
        if predicate["stay_owner"] and (not predicate["stay"] or (
                predicate["stay_owner"] != "their" and len(actor_names) != 1)):
            return ["unsupported accommodation purpose"]
        topic = actors["topic"]
        activity = predicate["meal"] or ("accommodation" if predicate["stay"] else topic)
        if activity is None or (topic and activity != topic):
            return ["missing or conflicting meal in booking statement"]
        place = venues[int(predicate["index"])]
        for actor in actor_names:
            later = predicate["before"]
            if later and (activity not in MEALTIMES or MEALTIMES.index(activity) >= MEALTIMES.index(later)
                          or not any(row[:3] == (actor, day, later) for row in expected)):
                return [f"unsupported meal order: {actor} {activity} before {later} on day {day}"]
            fact = (actor, day, activity, place)
            if fact not in expected:
                return [f"unsupported booking: {fact!r}"]
            observed.add(fact)
        previous_actors = actor_names
    return [f"missing booking: {fact!r}" for fact in sorted(expected - observed)]
