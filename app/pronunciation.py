"""Opt-in pronunciation for English TTS. No translation, network access or voice changes.

Return (source, English reading) pairs. Only the second string goes to synthesis.
These approximations are useful for rehearsing text, not language identification.
"""
import json
import os
from pathlib import Path
import re
import unicodedata as ud

MODES = ("la", "la-classical", "el", "exact")
ALIASES = {"la-ecclesiastical": "la", "el-gr": "el"}
ERROR = "language must be la, la-classical, el, exact or empty"


def language(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(ERROR)
    key = value.strip().lower()
    key = ALIASES.get(key, key)
    if key and key not in MODES:
        raise ValueError(ERROR)
    return key


# Keep matching exact to the voice selected after the normal fallback rules.
def local_words(voice, mode):
    home = os.environ.get("LOCALAPPDATA")
    if not voice or not home or not mode:
        return {}
    path = Path(home) / "ZW-ShipsComputer" / "pronunciation.json"
    try:
        with path.open("rb") as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            return {}
        data = json.loads(raw.decode("utf-8-sig"))
        items = data[voice][mode]
        if not isinstance(items, dict):
            return {}
        return {ud.normalize("NFC", k).lower(): v.strip() for k, v in items.items()
                if isinstance(v, str) and re.fullmatch(r"[A-Za-z][A-Za-z '\-]{0,78}[A-Za-z]|[A-Za-z]", v.strip())}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {}


# English-friendly exceptions for words that need more than letter substitution.
_COMMON = {
    "ad": "add", "astra": "ah-strah", "per": "pehr", "aspera": "ahs-peh-rah",
    "salve": "sahl-veh", "salvete": "sahl-veh-teh", "pax": "pahks", "tecum": "teh-koom",
    "et": "eht", "in": "een", "est": "ehst", "non": "nohn", "lux": "looks",
    "lumen": "loo-men", "fiat": "fee-aht", "omnia": "ohm-nee-ah", "parata": "pah-rah-tah",
    "sunt": "soont", "nauta": "now-tah", "nautae": "now-teh", "domum": "doh-moom",
    "semper": "sehm-pehr", "fidelis": "fee-deh-lees", "amor": "ah-mohr",
    "terra": "tehr-rah", "stella": "stehl-lah", "ignis": "ee-nyees", "mihi": "mee-kee",
    "nox": "nohks", "tempus": "tehm-poos", "audis": "ow-dees", "me": "meh",
    "sum": "soom", "tu": "too", "domine": "doh-mee-neh", "dominus": "doh-mee-noos",
    "ave": "ah-veh", "vale": "vah-leh", "vita": "vee-tah", "navis": "nah-vees",
    "caelum": "cheh-loom", "caeli": "cheh-lee", "caesar": "cheh-sahr",
    "veni": "veh-nee", "vidi": "vee-dee", "vici": "vee-chee",
    "gratia": "grah-tsee-ah", "gratias": "grah-tsee-ahs", "ago": "ah-goh",
    "excelsis": "ek-shel-sees", "gloria": "gloh-ree-ah", "deo": "deh-oh",
    "ecce": "eht-cheh", "scientia": "shee-ehn-tsee-ah", "regina": "reh-jee-nah",
    "qui": "kwee", "quod": "kwod", "quae": "kweh", "quia": "kwee-ah",
}
_CLASSICAL = {
    "salve": "sahl-weh", "salvete": "sahl-weh-teh", "nautae": "now-tie",
    "ave": "ah-weh", "vale": "wah-leh", "vita": "wee-tah", "navis": "nah-wees",
    "ignis": "eeng-nees", "mihi": "mee-hee", "caelum": "kye-loom", "caeli": "kye-lee",
    "caesar": "kye-sahr", "veni": "weh-nee", "vidi": "wee-dee", "vici": "wee-kee",
    "gratia": "grah-tee-ah", "gratias": "grah-tee-ahs", "quae": "kwye",
    "excelsis": "ek-skel-sees", "ecce": "ehk-keh", "scientia": "skee-ehn-tee-ah",
    "regina": "reh-ghee-nah",
}
_GREEK = {
    "γεια": "yah", "σου": "soo", "σας": "sahs", "καλημέρα": "kah-lee-meh-rah",
    "καλησπέρα": "kah-lee-speh-rah", "καληνύχτα": "kah-lee-neeh-tah",
    "ευχαριστώ": "ef-hah-ree-stoh", "παρακαλώ": "pah-rah-kah-loh",
    "με": "meh", "ακούς": "ah-koos", "μπορώ": "boh-roh", "να": "nah",
    "βοηθήσω": "voh-ee-thee-soh", "όλα": "oh-lah", "τα": "tah",
    "συστήματα": "see-stee-mah-tah", "είναι": "ee-neh", "έτοιμα": "eh-tee-mah",
    "δέστε": "theh-steh", "τις": "tees", "ζώνες": "zoh-ness",
    "τρία": "tree-ah", "δύο": "thee-oh", "ένα": "eh-nah", "εκτόξευση": "ek-tok-sef-see",
    "μπαίνουμε": "beh-noo-meh", "σε": "seh", "τροχιά": "troh-hyah",
    "αυτόματος": "af-toh-mah-tohs", "πιλότος": "pee-loh-tohs", "ενεργός": "eh-nehr-gohs",
    "χαμηλή": "hah-mee-lee", "στάθμη": "stah-thmee", "καυσίμων": "kaf-see-mohn",
    "ναι": "neh", "όχι": "oh-hee", "αύριο": "ahv-ree-oh", "αυτό": "ahf-toh",
    "μαΐου": "mah-ee-oo",
}

_LATIN = re.compile(r"[a-zāēīōūȳăĕĭŏŭáéíóúýàèìòùäëïöüÿæœǣ]+")
_GREEK_WORD = re.compile(r"[\u03ac-\u03ceΐ]+")
# Do not turn code, URLs, mail addresses, IDs, tag contents or numbers into syllables.
_TOKEN = re.compile(r"\[[^\]\n]*\]|(?:https?://|www\.)\S+|(?<!\S)\S+@\S+|[\w\u0300-\u036f]+|[^\w\s]|\s+", re.I)
_V = dict(a="ah", e="eh", i="ee", o="oh", u="oo", y="ee")
_GV = dict(zip("αεηιουω", ("ah", "eh", "ee", "ee", "oh", "ee", "oh")))
_GC = dict(zip("βγδζθκλμνξπρσςτφχψ", ("v","gh","th","z","th","k","l","m","n","ks","p","r","s","s","t","f","h","ps")))


def _bare(c):
    return ud.normalize("NFD", c)[0] if c else ""


def _join(units):
    # Each unit is (phones, nucleus). Put the last consonant before the next vowel.
    groups, between = [], []
    for phones, vowel in units:
        if not vowel:
            if phones:
                between.append(phones)
            continue
        if groups and len(between) > 1:
            groups[-1] += "".join(between[:-1])
            between = between[-1:]
        groups.append("".join(between) + phones)
        between = []
    if not groups:
        return "".join(between)
    groups[-1] += "".join(between)
    return "-".join(groups)


def _latin(word, classical):
    s = word.replace("æ", "ae").replace("ǣ", "ae").replace("œ", "oe")
    bare = "".join(map(_bare, s))
    if not any(c in _V for c in bare):
        return word
    if not any(x in word for x in "äëïöüÿ"):
        known = (_CLASSICAL.get(bare) if classical else None) or _COMMON.get(bare)
        if known:
            return known
    units = []
    i = 0
    while i < len(s):
        c, pair = bare[i], bare[i:i+2]
        nxt = bare[i+1:i+2]
        front = bare[i+2:i+3] in ("e", "i", "y") or bare[i+2:i+4] in ("ae", "oe")
        soft = not classical and (nxt in ("e", "i", "y") or bare[i+1:i+3] in ("ae", "oe"))
        if pair in ("ae", "oe", "au") and s[i+1] not in "äëïöüÿ":
            units.append(({"ae": "eye" if classical else "eh", "oe": "oy" if classical else "eh", "au": "ow"}[pair], True))
            i += 2
            continue
        if c == "i" and i == 0 and nxt in _V and s[i] == "i":
            sound = "y"
        elif c in _V:
            units.append((_V[c], True))
            i += 1
            continue
        elif pair in ("qu", "ph", "ch", "th", "rh", "gn"):
            sound = {"qu":"kw", "ph":"f", "ch":"k", "th":"t", "rh":"r", "gn":"ngn" if classical else "ny"}[pair]
            i += 1
        elif pair == "sc" and front and not classical:
            sound = "sh"
            i += 1
        elif c == "t" and nxt == "i" and bare[i+2:i+3] in _V and i and bare[i-1] not in "stx" and not classical:
            sound = "ts"
        else:
            sound = {"c":"ch" if soft else "k", "g":"j" if soft else "g", "j":"y",
                     "v":"w" if classical else "v", "x":"ks", "h":"h" if classical else ""}.get(c,c)
        units.append((sound, False))
        i += 1
    return _join(units)


def _greek(word):
    if word in _GREEK:
        return _GREEK[word]
    s = "".join(map(_bare, word))
    units = []
    i = 0
    while i < len(s):
        pair = s[i:i+2]
        c = s[i]
        if pair in ("αι","ει","οι","υι","ου","αυ","ευ","ηυ") and word[i+1] not in "ϊϋΐΰ" and word[i] not in "άέήίόύώ":
            if pair in ("αυ","ευ","ηυ"):
                units.append((_GV[c], True))
                units.append(("f" if s[i+2:i+3] in frozenset("θκξπσςτφχψ") else "v", False))
            else:
                units.append(({"αι":"eh","ου":"oo"}.get(pair,"ee"),True))
            i += 2
            continue
        if pair in ("μπ","ντ","γκ","γγ","γχ","τσ","τζ"):
            sound = {"μπ":"mb" if i else "b","ντ":"nd" if i else "d","γκ":"ng" if i else "g",
                     "γγ":"ng","γχ":"nh","τσ":"ts","τζ":"dz"}[pair]
            units.append((sound,False))
            i += 2
            continue
        if c in _GV:
            units.append((_GV[c],True))
        elif c == "γ" and (s[i+1:i+2] in ("ε","η","ι","υ") or s[i+1:i+3] in ("αι","οι")):
            units.append(("y",False))
        else:
            units.append((_GC.get(c,c),False))
        i += 1
    return _join(units)


def tokens(text, mode, words):
    """Keep original code points in the source, normalize only the reading."""
    greek = mode == "el"
    for match in _TOKEN.finditer(text):
        raw = match.group()
        key = ud.normalize("NFC", raw).lower()
        if greek and key == ";":
            out = "?"
        elif (mode and len(key) <= 64 and (_GREEK_WORD if greek else _LATIN).fullmatch(key)):
            out = words.get(key)
            if not out:
                out = _greek(key) if greek else _latin(key, mode == "la-classical")
        else:
            out = raw
        yield raw, out


def exact(text, voice):
    """Use one locally supplied reading for the entire line or refuse it."""
    key = ud.normalize("NFC", text.strip()).lower()
    line = local_words(voice, "exact").get(key)
    if (not line or not voice or len(key) > 180 or not re.fullmatch(r"[^\W\d_]+(?:[ '’\-][^\W\d_]+)*[.!?]?", key)
            or re.search(r"([a-z])\1\1", line, re.I)):
        raise ValueError("No matching exact reading for this voice and complete line.")
    return line + (key[-1] if key[-1] in ".!?" else "")


def render(text, mode, voice=""):
    mode = language(mode)
    if mode == "exact":
        return exact(text, voice)
    if not mode:
        return text
    return "".join(b for _, b in tokens(text, mode, local_words(voice, mode)))


def pieces(text, mode, words, limit):
    """Bound both views after expansion, without ever splitting an ordinary word or tag."""
    src, said = "", ""
    for raw, out in tokens(text, mode, words):
        if max(len(src)+len(raw),len(said)+len(out)) > limit and src.strip():
            yield src.strip(), said.strip()
            src = said = ""
        if max(len(raw),len(out)) > limit:
            # Opaque long identifiers stay literal. No useful respelling can fit.
            for i in range(0,len(raw),limit):
                item = raw[i:i+limit]
                if item.strip():
                    yield item, item
            continue
        src += raw
        said += out
    if src.strip():
        yield src.strip(), said.strip()
