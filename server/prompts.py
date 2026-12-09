"""Teleprompter prompt set and spoken-form text normalization.

The displayed prompt must equal the stored transcript, so digits and symbols
are expanded to the words a speaker would actually say. metadata.csv is
pipe-delimited, so a pipe character is never allowed in a prompt.
"""
import re
import sys
from pathlib import Path

from num2words import num2words

# Public-domain Harvard Sentences (IEEE 1969), lists 1-10.
HARVARD_SENTENCES = [
    "The birch canoe slid on the smooth planks.",
    "Glue the sheet to the dark blue background.",
    "It's easy to tell the depth of a well.",
    "These days a chicken leg is a rare dish.",
    "Rice is often served in round bowls.",
    "The juice of lemons makes fine punch.",
    "The box was thrown beside the parked truck.",
    "The hogs were fed chopped corn and garbage.",
    "Four hours of steady work faced us.",
    "A large size in stockings is hard to sell.",
    "The boy was there when the sun rose.",
    "A rod is used to catch pink salmon.",
    "The source of the huge river is the clear spring.",
    "Kick the ball straight and follow through.",
    "Help the woman get back to her feet.",
    "A pot of tea helps to pass the evening.",
    "Smoky fires lack flame and heat.",
    "The soft cushion broke the man's fall.",
    "The salt breeze came across from the sea.",
    "The girl at the booth sold fifty bonds.",
    "The small pup gnawed a hole in the sock.",
    "The fish twisted and turned on the bent hook.",
    "Press the pants and sew a button on the vest.",
    "The swan dive was far short of perfect.",
    "The beauty of the view stunned the young boy.",
    "Two blue fish swam in the tank.",
    "Her purse was full of useless trash.",
    "The colt reared and threw the tall rider.",
    "It snowed, rained, and hailed the same morning.",
    "Read verse out loud for pleasure.",
    "Hoist the load to your left shoulder.",
    "Take the winding path to reach the lake.",
    "Note closely the size of the gas tank.",
    "Wipe the grease off his dirty face.",
    "Mend the coat before you go out.",
    "The wrist was badly strained and hung limp.",
    "The stray cat gave birth to kittens.",
    "The young girl gave no clear response.",
    "The meal was cooked before the bell rang.",
    "What joy there is in living.",
    "A king ruled the state in the early days.",
    "The ship was torn apart on the sharp reef.",
    "Sickness kept him home the third week.",
    "The wide road shimmered in the hot sun.",
    "The lazy cow lay in the cool grass.",
    "Lift the square stone over the fence.",
    "The rope will bind the seven books at once.",
    "Hop over the fence and plunge in.",
    "The friendly gang left the drug store.",
    "Mesh wire keeps chicks inside.",
    "The frosty air passed through the coat.",
    "The crooked maze failed to fool the mouse.",
    "Adding fast leads to wrong sums.",
    "The show was a flop from the very start.",
    "A saw is a tool used for making boards.",
    "The wagon moved on well oiled wheels.",
    "March the soldiers past the next hill.",
    "A cup of sugar makes sweet fudge.",
    "Place a rosebush near the porch steps.",
    "Both lost their lives in the raging storm.",
    "A cramp is no small danger on a swim.",
    "He said the same phrase thirty times.",
    "Pluck the bright rose without leaves.",
    "Two plus seven is less than ten.",
    "The glow deepened in the eyes of the sweet girl.",
    "Bring your problems to the wise chief.",
    "Write a fond note to the friend you cherish.",
    "Clothes and lodging are free to new men.",
    "We frown when events take a bad turn.",
    "Port is a strong wine with a smoky taste.",
    "The young kid jumped the rusty gate.",
    "Guess the results from the first scores.",
    "A salt pickle tastes fine with ham.",
    "The just claim got the right verdict.",
    "These thistles bend in a high wind.",
    "Pure bred poodles have curls.",
    "The tree top waved in a graceful way.",
    "The spot on the blotter was made by green ink.",
    "Mud was spattered on the front of his white shirt.",
    "The sun came up to light the eastern sky.",
    "Cats and dogs each hate the other.",
    "The pipe began to rust while new.",
    "Open the crate but don't break the glass.",
    "Add the sum to the product of these three.",
    "Thieves who rob friends deserve jail.",
    "The ripe taste of cheese improves with age.",
    "Act on these orders with great speed.",
    "The hog crawled under the high fence.",
    "Move the vat over the hot fire.",
    "The bark of the pine tree was shiny and dark.",
    "Leaves turn brown and yellow in the fall.",
    "The pennant waved when the wind blew.",
    "Split the log with a quick, sharp blow.",
    "Burn peat after the logs give out.",
    "He ordered peach pie with ice cream.",
    "Weave the carpet on the right hand side.",
    "Hemp is a weed found in parts of the tropics.",
    "A lame back kept his score low.",
    "We find joy in the simplest things.",
]

_ABBREVIATIONS = {
    "Mr.": "Mister",
    "Mrs.": "Missus",
    "Ms.": "Miss",
    "Dr.": "Doctor",
    "St.": "Saint",
    "vs.": "versus",
    "etc.": "et cetera",
    "e.g.": "for example",
    "i.e.": "that is",
    "approx.": "approximately",
    "Ltd.": "Limited",
}
# Abbreviations after which a period does not end a sentence.
_NO_BREAK = ("Mr.", "Mrs.", "Ms.", "Dr.", "St.", "vs.", "e.g.", "i.e.", "approx.", "Ltd.")


def _words(n: int) -> str:
    return num2words(n).replace("-", " ").replace(",", "")


def _digits(s: str) -> str:
    return " ".join(_words(int(c)) for c in s)


def _rand(m: re.Match) -> str:
    whole = int(m.group(1).replace(",", ""))
    cents = m.group(2)
    out = f"{_words(whole)} rand"
    if cents and int(cents):
        out += f" {_words(int(cents))} cents"
    return out


def _decimal(m: re.Match) -> str:
    return f"{_words(int(m.group(1)))} point {_digits(m.group(2))}"


def _ordinal(m: re.Match) -> str:
    return num2words(int(m.group(1)), to="ordinal").replace("-", " ").replace(",", "")


def to_spoken(text: str) -> str:
    """Expand written forms (R50, 24/7, 20%, &, abbreviations) to spoken words."""
    t = text
    t = t.replace("—", " - ").replace("–", " - ")
    t = t.replace("‘", "'").replace("’", "'")
    t = t.replace("“", '"').replace("”", '"')
    t = t.replace("|", " ")
    t = re.sub(r"\.{3,}|…", ",", t)
    t = re.sub(r",\s*,", ",", t)

    for abbr, full in _ABBREVIATIONS.items():
        t = re.sub(rf"(?<![\w.]){re.escape(abbr)}(?=\s|$)", full, t)

    t = re.sub(r"\b24\s*/\s*7\b", "twenty four seven", t)
    t = re.sub(r"\bR\s?(\d[\d,]*)(?:\.(\d{2}))?\b", _rand, t)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"\s*&\s*", " and ", t)
    t = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", _ordinal, t)
    t = re.sub(r"\b(\d+)\.(\d+)\b", _decimal, t)
    t = re.sub(r"\b\d[\d,]*\b", lambda m: _words(int(m.group(0).replace(",", ""))), t)

    return re.sub(r"[ \t]+", " ", t).strip()


def split_sentences(text: str) -> list[str]:
    """Split text into sentences on . ! ? (not after known abbreviations)."""
    flat = re.sub(r"\s+", " ", re.sub(r"\.{3,}|…", ",", text)).strip()
    out, start = [], 0
    for m in re.finditer(r"[.!?]+[\"')]*(?=\s|$)", flat):
        chunk = flat[start:m.end()]
        if chunk.endswith(_NO_BREAK) and chunk.split()[-1] in _NO_BREAK:
            continue
        out.append(chunk.strip())
        start = m.end()
    rest = flat[start:].strip()
    if rest:
        out.append(rest)
    return [s for s in out if s]


def load_prompts(path: str) -> list[str]:
    """One prompt per non-blank line. Pipes are stripped (metadata.csv delimiter)."""
    prompts = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = re.sub(r"\s+", " ", line.replace("|", " ")).strip()
        if line:
            prompts.append(line)
    return prompts


def generate(script_path: str, out_path: str) -> list[str]:
    ad = [to_spoken(s) for s in split_sentences(Path(script_path).read_text(encoding="utf-8"))]
    lines = [re.sub(r"\s+", " ", l.replace("|", " ")).strip() for l in HARVARD_SENTENCES + ad]
    lines = [l for l in lines if l]
    Path(out_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    script = sys.argv[1] if len(sys.argv) > 1 else str(here.parent / "restaurant_script.txt")
    n = len(generate(script, str(here / "prompts.txt")))
    print(f"wrote {n} prompts")
