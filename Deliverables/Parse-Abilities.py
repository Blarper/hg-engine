
import json
import re
from html.parser import HTMLParser
from pathlib import Path


# ============================================================
# CONFIGURATION
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent

INPUT_HTML = PROJECT_ROOT / "Deliverables" / "Abilities.html"
OUTPUT_JSON = SCRIPT_DIR / "abilities.json"


# ============================================================
# HTML PARSER
# ============================================================

class AbilityTableParser(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)

        self.table_depth = 0
        self.target_table_depth = None

        self.row_depth = None
        self.current_row = None
        self.current_cell = None
        self.rows = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "table":
            self.table_depth += 1

            classes = attrs.get("class", "").split()

            # Find the main sortable abilities table.
            if (
                "sortable" in classes
                and self.target_table_depth is None
            ):
                self.target_table_depth = self.table_depth

        elif (
            tag == "tr"
            and self.target_table_depth == self.table_depth
        ):
            self.current_row = []
            self.row_depth = self.table_depth

        elif (
            tag in ("td", "th")
            and self.current_row is not None
            and self.table_depth == self.row_depth
        ):
            self.current_cell = {
                "text": [],
                "attributes": attrs
            }

    def handle_data(self, data):
        if self.current_cell is not None:
            self.current_cell["text"].append(data)

    def handle_endtag(self, tag):

        if tag in ("td", "th") and self.current_cell is not None:
            text = "".join(self.current_cell["text"])
            text = re.sub(r"\s+", " ", text).strip()

            self.current_cell["text"] = text
            self.current_row.append(self.current_cell)
            self.current_cell = None

        elif (
            tag == "tr"
            and self.current_row is not None
            and self.table_depth == self.row_depth
        ):
            if self.current_row:
                self.rows.append(self.current_row)

            self.current_row = None
            self.row_depth = None

        elif tag == "table":
            if self.table_depth == self.target_table_depth:
                self.target_table_depth = None

            self.table_depth -= 1

# ============================================================
# HELPERS
# ============================================================

def ability_id_from_name(name):
    """
    Convert a displayed ability name into an engine-style ID.

    Example:
        Speed Boost -> ABILITY_SPEED_BOOST
    """

    name = name.upper()

    # Normalize common punctuation.
    name = name.replace("'", "")
    name = name.replace(".", "")
    name = name.replace("♀", "F")
    name = name.replace("♂", "M")

    # Replace remaining non-alphanumeric characters with underscores.
    name = re.sub(r"[^A-Z0-9]+", "_", name)
    name = name.strip("_")

    return f"ABILITY_{name}"


def get_generation(cell):
    """
    Read the generation from data-sort-value when available.
    Otherwise, fall back to the visible Roman numeral.
    """

    sort_value = cell["attributes"].get("data-sort-value")

    if sort_value and sort_value.isdigit():
        return int(sort_value)

    roman = cell["text"].strip().upper()

    roman_values = {
        "I": 1,
        "II": 2,
        "III": 3,
        "IV": 4,
        "V": 5,
        "VI": 6,
        "VII": 7,
        "VIII": 8,
        "IX": 9
    }

    return roman_values.get(roman)


# ============================================================
# LOAD ABILITIES
# ============================================================

def load_abilities(path):

    if not path.exists():
        raise FileNotFoundError(
            f"Could not find abilities HTML file: {path}"
        )

    html = path.read_text(encoding="utf-8")

    parser = AbilityTableParser()
    parser.feed(html)

    abilities = {}
    errors = []

    for row in parser.rows:

        # Expected columns:
        # Number | Name | Description | Generation

        if len(row) < 4:
            continue

        number = row[0]["text"]
        name = row[1]["text"]
        description = row[2]["text"]
        generation = get_generation(row[3])

        # Ignore headers and incomplete rows.
        if not number.isdigit():
            continue

        if not name or not description:
            continue

        ability_id = ability_id_from_name(name)

        if ability_id in abilities:
            errors.append(
                f"Duplicate ability ID: {ability_id}"
            )
            continue

        abilities[ability_id] = {
            "number": int(number),
            "name": name,
            "description": description,
            "generation": generation
        }

    return abilities, errors


# ============================================================
# MAIN
# ============================================================

# ============================================================
# MAIN
# ============================================================

def main():

    print("Reading abilities...", flush=True)

    abilities, errors = load_abilities(INPUT_HTML)

    OUTPUT_JSON.write_text(
        json.dumps(
            abilities,
            indent=4,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    print(f"Abilities parsed: {len(abilities)}", flush=True)
    print(f"Output saved to: {OUTPUT_JSON}", flush=True)

    if errors:
        print("\nWarnings:", flush=True)

        for error in errors:
            print(f"  - {error}", flush=True)


if __name__ == "__main__":

    import traceback

    try:
        main()

    except Exception:
        error_log = SCRIPT_DIR / "abilities_error.txt"

        error_log.write_text(
            traceback.format_exc(),
            encoding="utf-8"
        )

        print("\nAn error occurred!", flush=True)
        print(f"Error details saved to: {error_log}", flush=True)

    input("\nPress Enter to close...")