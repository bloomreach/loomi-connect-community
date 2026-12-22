"""Simulated contextual personalisation (CP) tests with planted answers.

Used by the tests of engagement-contextual-personalisation-report. There is no
real CP test with enough data to test the report on, so this makes one up:

- a made-up population with the attributes the report's stand-ins measure
  (orders, days since last purchase, order value, product views, campaign
  response, device, time of day, weekday, country);
- planted preferences: which variant each kind of customer really prefers;
- a split into a CP group and a random comparison group;
- a CP group run by a simple learning model (Thompson sampling on the kinds of
  customer it can see, plus a fixed share of decisions made at random),
  learning in daily batches over several weeks;
- counts added up into exactly the input cp_report.py takes, as the skill's
  aggregate queries would return them.

It is not Loomi's model. It only has to behave like one closely enough that the
report can be checked against answers we know. Run it directly to print one
simulated input:

    python tests/engagement/cp_simulation.py personalising

Standard library only, and deterministic for a given seed.
"""
import json
import math
import random
import sys

VARIANTS = ("Variant A", "Variant B")

# Each attribute: (name, [(band, share)]). Order bands drive days-since-purchase and order value.
ORDERS = [("0", 0.45), ("1", 0.25), ("2-4", 0.20), ("5+", 0.10)]
DEVICE = [("Mobile", 0.6), ("Desktop", 0.4)]
RESPONSE = [("Never", 0.4), ("Opened", 0.4), ("Clicked", 0.2)]
VIEWS = [("None", 0.3), ("1-5", 0.45), ("6+", 0.25)]
DAYPART = [("Morning", 0.3), ("Afternoon", 0.4), ("Evening", 0.3)]
COUNTRY = [("US", 0.6), ("GB", 0.25), ("DE", 0.15)]

CATEGORIES = [
    ("Purchase history", ["Orders", "Days since last purchase", "Average order value"]),
    ("Campaign response", ["Campaign response, last 90 days"]),
    ("Browsing behaviour", ["Product views, last 30 days"]),
    ("Time and preferences", ["Time of the decision", "Weekday or weekend"]),
    ("Session activity", ["Device"]),
    ("Customer profile", ["Country"]),
]


def pick(rng, bands):
    x, total = rng.random(), 0.0
    for band, share in bands:
        total += share
        if x < total:
            return band
    return bands[-1][0]


def customer(rng):
    c = {"Orders": pick(rng, ORDERS), "Device": pick(rng, DEVICE),
         "Campaign response, last 90 days": pick(rng, RESPONSE),
         "Product views, last 30 days": pick(rng, VIEWS), "Time of the decision": pick(rng, DAYPART),
         "Weekday or weekend": "Weekend" if rng.random() < 2 / 7 else "Weekday",
         "Country": pick(rng, COUNTRY)}
    if c["Orders"] == "0":
        c["Days since last purchase"] = "Never bought"
        c["Average order value"] = "No orders"
    else:
        recent = {"1": 0.3, "2-4": 0.55, "5+": 0.75}[c["Orders"]]
        c["Days since last purchase"] = "Under 90" if rng.random() < recent else "90+"
        c["Average order value"] = "Over 80" if rng.random() < 0.4 else "Up to 80"
    return c


# ---------- planted preferences ----------
# Each returns the chance this customer reaches the goal (here: clicks) with each variant.

def base_rate(c):
    return 0.05 * {"Never": 0.5, "Opened": 1.0, "Clicked": 1.8}[c["Campaign response, last 90 days"]]


def personalising(c):
    """Repeat buyers (2+ orders) much prefer B; everyone else prefers A. Mobile adds a little to A."""
    rate, repeat = base_rate(c), c["Orders"] in ("2-4", "5+")
    a = rate * (1.15 if c["Device"] == "Mobile" else 1.0)
    b = rate * (1.8 if repeat else 0.7)
    return {"Variant A": a, "Variant B": b}


def one_winner(c):
    """B is better for everyone by the same amount."""
    rate = base_rate(c)
    return {"Variant A": rate, "Variant B": rate * 1.3}


def no_preference(c):
    """Nobody prefers either variant."""
    rate = base_rate(c)
    return {"Variant A": rate, "Variant B": rate}


def hidden_driver(c):
    """Preference depends on country, which the model can't see."""
    rate = base_rate(c)
    return {"Variant A": rate * (1.6 if c["Country"] == "DE" else 1.0),
            "Variant B": rate * (0.6 if c["Country"] == "DE" else 1.1)}


PLANTED = {"personalising": personalising, "one_winner": one_winner, "no_preference": no_preference,
           "hidden_driver": hidden_driver}

# What the simulated model can see. Loomi's own inputs are hidden from the report, as they are in Bloomreach.
MODEL_FEATURES = ("Orders", "Device", "Campaign response, last 90 days")


# ---------- the simulated CP model ----------

class Model:
    """Thompson sampling per kind of customer (a normal approximation of each variant's goal rate so far, drawn
    once per decision), with a fixed share of decisions made at random (exploration)."""

    def __init__(self, rng, exploration):
        self.rng, self.exploration = rng, exploration
        self.wins, self.tries = {}, {}
        self.pending = []

    def context(self, c):
        return tuple(c[f] for f in MODEL_FEATURES)

    def choose(self, c):
        if self.rng.random() < self.exploration:
            return VARIANTS[int(self.rng.random() * len(VARIANTS))]
        ctx = self.context(c)
        def draw(v):
            w, n = self.wins.get((ctx, v), 0), self.tries.get((ctx, v), 0)
            mean = (w + 1) / (n + 2)
            return self.rng.gauss(mean, math.sqrt(mean * (1 - mean) / (n + 3)))
        return max(VARIANTS, key=draw)

    def record(self, c, variant, won):
        self.pending.append((self.context(c), variant, won))

    def learn(self):
        """Feedback arrives in daily batches, as attributed goals do."""
        for ctx, v, won in self.pending:
            self.tries[(ctx, v)] = self.tries.get((ctx, v), 0) + 1
            self.wins[(ctx, v)] = self.wins.get((ctx, v), 0) + int(won)
        self.pending = []


# ---------- simulation ----------

def empty_cell():
    return {v: {"customers": 0, "goals": 0} for v in VARIANTS}


def add(cell, variant, won):
    cell[variant]["customers"] += 1
    cell[variant]["goals"] += int(won)


def simulate(planted="personalising", customers=120000, weeks=8, cp_share=0.8, exploration=0.05,
             learning_weeks=2, seed=1, combined=("Orders", "Device")):
    """Returns the cp_report.py input for one simulated test, plus the planted truth under "_truth"."""
    rng = random.Random(seed)
    model = Model(rng, exploration)
    truth = PLANTED[planted]
    per_day = customers // (weeks * 7)
    stand_ins = [s for _, names in CATEGORIES for s in names]
    groups = {"cp": empty_cell(), "comparison": empty_cell()}
    bands = {s: {} for s in stand_ins}
    pair_name = " and ".join(combined)
    bands[pair_name] = {}
    weekly = []
    for week in range(weeks):
        week_counts = {v: 0 for v in VARIANTS}
        for _day in range(7):
            for _ in range(per_day):
                c = customer(rng)
                c[pair_name] = ", ".join(c[s] for s in combined)
                in_cp = rng.random() < cp_share
                variant = model.choose(c) if in_cp else VARIANTS[int(rng.random() * len(VARIANTS))]
                won = rng.random() < truth(c)[variant]
                for s in bands:
                    band = bands[s].get(c[s])
                    if band is None:
                        band = bands[s][c[s]] = {"cp": empty_cell(), "comparison": empty_cell(),
                                                 "weekly": [{v: 0 for v in VARIANTS} for _ in range(weeks)]}
                    if in_cp:
                        band["weekly"][week][variant] += 1
                if in_cp:
                    model.record(c, variant, won)
                    week_counts[variant] += 1
                if week < learning_weeks:
                    continue  # the report leaves the learning period out of outcomes
                group = "cp" if in_cp else "comparison"
                add(groups[group], variant, won)
                for s in bands:
                    add(bands[s][c[s]][group], variant, won)
            model.learn()
        weekly.append(week_counts)
    out = build_input(planted, groups, bands, weekly, cp_share, learning_weeks, weeks, pair_name)
    out["_truth"]["exploration"] = exploration
    return out


def build_input(planted, groups, bands, weekly, cp_share, learning_weeks, weeks, pair_name):
    def cells(cell):
        return {v: dict(n) for v, n in cell.items()}

    def stand_in(name):
        return {"name": name, "bands": [{"band": b, "cp": cells(x["cp"]), "comparison": cells(x["comparison"]),
                                         "weekly": x["weekly"]} for b, x in sorted(bands[name].items())]}

    return {
        "name": f"Simulated CP test ({planted.replace('_', ' ')})",
        "channel": "scenario email",
        "mode": "optimized",
        "goal_label": "Clicked",
        "planned": {"cp": round(cp_share * 100), "comparison": round((1 - cp_share) * 100)},
        "weeks_run": weeks,
        "learning_weeks_left_out": learning_weeks,
        "variants": list(VARIANTS),
        "groups": {g: cells(x) for g, x in groups.items()},
        "weekly": weekly,
        "categories": [{"category": cat, "ticked": True, "stand_ins": [stand_in(s) for s in names]}
                       for cat, names in CATEGORIES],
        "combined": [stand_in(pair_name)],
        "_truth": {"planted": planted, "exploration": None},
    }


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "personalising"
    print(json.dumps(simulate(which), indent=1))
