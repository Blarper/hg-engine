
import json
import re
from pathlib import Path
from collections import defaultdict, Counter


# ==========================================================
# CONFIGURATION
# ==========================================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = Path(__file__).resolve().parent

INPUT_LEARNSETS = (
    PROJECT_ROOT / "data" / "learnsets" / "learnsets.json"
)

INPUT_SPECIES = PROJECT_ROOT / "data" / "Species.c"
INPUT_EVOLUTIONS = PROJECT_ROOT / "data" / "Evolutions.c"

# Keep generated files beside this script in Deliverables/.
OUTPUT_DIR = SCRIPT_DIR

CATEGORIES = [
    "LevelMoves",
    "MachineMoves",
    "EggMoves",
    "TutorMoves"
]


# ==========================================================
# C SOURCE PARSING UTILITIES
# ==========================================================

def remove_comments(source):
    """
    Remove C comments without modifying strings.
    Preserves line breaks and string contents.
    """

    result = []
    i = 0
    in_string = False
    in_char = False

    while i < len(source):

        char = source[i]
        next_char = source[i + 1] if i + 1 < len(source) else ""

        if in_string or in_char:

            result.append(char)

            if char == "\\" and i + 1 < len(source):
                i += 1
                result.append(source[i])

            elif in_string and char == '"':
                in_string = False

            elif in_char and char == "'":
                in_char = False

        elif char == '"':
            in_string = True
            result.append(char)

        elif char == "'":
            in_char = True
            result.append(char)

        elif char == "/" and next_char == "/":

            while i < len(source) and source[i] != "\n":
                i += 1

            result.append("\n")

        elif char == "/" and next_char == "*":

            i += 2

            while i < len(source) - 1:

                if source[i] == "*" and source[i + 1] == "/":
                    i += 1
                    break

                if source[i] == "\n":
                    result.append("\n")

                i += 1

        else:
            result.append(char)

        i += 1

    return "".join(result)


def extract_brace_block(source, opening_index):
    """
    Extract a complete {...} block.

    Ignores braces inside strings and character literals.
    Returns the block contents and ending index.
    """

    depth = 0
    in_string = False
    in_char = False
    i = opening_index

    while i < len(source):

        char = source[i]

        if in_string or in_char:

            if char == "\\":
                i += 2
                continue

            if in_string and char == '"':
                in_string = False

            elif in_char and char == "'":
                in_char = False

        elif char == '"':
            in_string = True

        elif char == "'":
            in_char = True

        elif char == "{":
            depth += 1

        elif char == "}":

            depth -= 1

            if depth == 0:
                return source[opening_index + 1:i], i

        i += 1

    raise ValueError("Unmatched opening brace in C source")


def split_top_level(source):
    """
    Split comma-separated C initializer values.

    Nested braces and strings are preserved.
    """

    parts = []

    start = 0
    depth = 0
    in_string = False
    in_char = False
    i = 0

    while i < len(source):

        char = source[i]

        if in_string or in_char:

            if char == "\\":
                i += 2
                continue

            if in_string and char == '"':
                in_string = False

            elif in_char and char == "'":
                in_char = False

        elif char == '"':
            in_string = True

        elif char == "'":
            in_char = True

        elif char == "{":
            depth += 1

        elif char == "}":
            depth -= 1

        elif char == "," and depth == 0:

            value = source[start:i].strip()

            if value:
                parts.append(value)

            start = i + 1

        i += 1

    remaining = source[start:].strip()

    if remaining:
        parts.append(remaining)

    return parts


def parse_c_string(value):
    """
    Decode a C string literal into a Python string.
    """

    value = value.strip()

    try:
        return json.loads(value)

    except json.JSONDecodeError:
        raise ValueError(f"Invalid C string literal: {value}")


def parse_c_value(value):
    """
    Convert a C initializer value into Python data.

    Supports:
    - Nested structures
    - Arrays
    - Strings
    - Integers
    - Negative integers
    - Enum identifiers
    """

    value = value.strip()

    if not value:
        return None

    # Nested initializer
    if value.startswith("{"):

        if not value.endswith("}"):
            raise ValueError(f"Invalid initializer: {value}")

        contents = value[1:-1].strip()

        if not contents:
            return []

        parts = split_top_level(contents)

        # Determine whether this is a structure
        # containing designated fields.
        if all(
            re.match(r"^\.[A-Za-z_]\w*\s*=", part)
            for part in parts
        ):

            result = {}

            for part in parts:

                match = re.match(
                    r"^\.(\w+)\s*=\s*(.*)$",
                    part,
                    re.DOTALL
                )

                if not match:
                    continue

                key = match.group(1)
                raw_value = match.group(2)

                result[key] = parse_c_value(raw_value)

            return result

        # Otherwise, treat it as an array.
        return [
            parse_c_value(part)
            for part in parts
        ]

    # String literal
    if value.startswith('"'):
        return parse_c_string(value)

    # Integer
    if re.fullmatch(r"-?\d+", value):
        return int(value)

    # Floating-point number
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)

    # Enum or other C identifier
    if re.fullmatch(r"[A-Za-z_]\w*", value):
        return value

    raise ValueError(f"Unsupported C initializer value: {value}")


# ==========================================================
# SPECIES PARSER
# ==========================================================

def load_species():

    print("\nLoading Species.c...")

    if not INPUT_SPECIES.exists():
        raise FileNotFoundError(
            f"Species.c not found: {INPUT_SPECIES}"
        )

    source = INPUT_SPECIES.read_text(encoding="utf-8")

    source = remove_comments(source)

    species = {}
    errors = []

    pattern = re.compile(
        r"\[\s*(SPECIES_[A-Za-z0-9_]+)\s*\]\s*=\s*\{"
    )

    matches = list(pattern.finditer(source))

    for match in matches:

        species_id = match.group(1)

        # Ignore the template species.
        if species_id == "SPECIES_NONE":
            continue

        try:

            opening_index = source.find("{", match.start())

            block, _ = extract_brace_block(
                source,
                opening_index
            )

            parsed = parse_c_value("{" + block + "}")

            if not isinstance(parsed, dict):
                raise ValueError("Species initializer is not a dictionary")

            species[species_id] = parsed

        except Exception as error:

            errors.append(
                f"{species_id}: {error}"
            )

    print(f"Species found: {len(matches)}")
    print(f"Species successfully parsed: {len(species)}")
    print(f"Species parsing errors: {len(errors)}")

    return species, errors


# ==========================================================
# EVOLUTION PARSER
# ==========================================================

def load_evolutions():

    print("\nLoading Evolution.c...")

    if not INPUT_EVOLUTIONS.exists():
        raise FileNotFoundError(
            f"Evolution.c not found: {INPUT_EVOLUTIONS}"
        )

    source = remove_comments(
        INPUT_EVOLUTIONS.read_text(encoding="utf-8")
    )

    evolutions = {}
    errors = []

    pattern = re.compile(
        r"\[\s*(SPECIES_[A-Za-z0-9_]+)\s*\]\s*=\s*\{"
    )

    matches = list(pattern.finditer(source))

    for match in matches:

        species_id = match.group(1)

        # The first table entry is a template and is not a real Pokémon.
        if species_id == "SPECIES_NONE":
            continue

        try:
            opening_index = source.find("{", match.start())
            block, _ = extract_brace_block(source, opening_index)
            parsed = parse_c_value("{" + block + "}")

            if not isinstance(parsed, dict):
                raise ValueError("Evolution initializer is not a structure")

            entries = parsed.get("entries", [])
            if not isinstance(entries, list):
                raise ValueError("Evolution entries are not an array")

            evolutions[species_id] = entries

        except Exception as error:
            errors.append(f"{species_id}: {error}")

    print(f"Evolution tables found: {len(matches)}")
    print(f"Evolution tables successfully parsed: {len(evolutions)}")
    print(f"Evolution parsing errors: {len(errors)}")

    return evolutions, errors


def readable_identifier(value, prefixes=()):
    """Convert a C enum identifier into a readable title-cased label."""
    result = str(value or "")
    for prefix in prefixes:
        if result.startswith(prefix):
            result = result[len(prefix):]
            break
    return result.replace("_", " ").strip().lower().title()


def describe_evolution(method, parameter):
    """Turn an evolution enum and parameter into a concise UI requirement."""

    if method == "EVO_LEVEL":
        return f"Level {parameter}"

    if method == "EVO_TRADE":
        return "Trade"

    if method == "EVO_STONE":
        item_name = readable_identifier(parameter, prefixes=("ITEM_",))
        return f"Use Item: {item_name}"

    method_name = readable_identifier(method, prefixes=("EVO_",))

    if isinstance(parameter, str) and parameter.startswith("ITEM_"):
        parameter_name = readable_identifier(parameter, prefixes=("ITEM_",))
        return f"{method_name}: {parameter_name}"

    if isinstance(parameter, str) and parameter.startswith("TYPE_"):
        parameter = readable_identifier(parameter, prefixes=("TYPE_",))

    if parameter not in (None, 0, "0", ""):
        return f"{method_name}: {parameter}"

    return method_name or "Unknown method"


def process_evolutions(raw_evolutions):
    """Build forward and reverse evolution relationships."""

    processed = {
        species_id: {"evolvesTo": [], "evolvesFrom": []}
        for species_id in raw_evolutions
    }
    errors = []

    for species_id, entries in raw_evolutions.items():
        for entry in entries:
            if not isinstance(entry, list) or len(entry) < 3:
                errors.append(f"{species_id}: Invalid evolution entry {entry!r}")
                continue

            method, parameter, target_id = entry[:3]

            if method == "EVO_NONE":
                continue

            if not isinstance(method, str) or not method.startswith("EVO_"):
                errors.append(f"{species_id}: Invalid evolution method {method!r}")
                continue

            if not isinstance(target_id, str) or not target_id.startswith("SPECIES_") or target_id == "SPECIES_NONE":
                errors.append(f"{species_id}: Invalid evolution target {target_id!r}")
                continue

            relationship = {
                "species": target_id,
                "method": method,
                "parameter": parameter,
                "requirement": describe_evolution(method, parameter)
            }

            processed.setdefault(species_id, {"evolvesTo": [], "evolvesFrom": []})
            processed[species_id]["evolvesTo"].append(relationship)

            reverse_relationship = {
                "species": species_id,
                "method": method,
                "parameter": parameter,
                "requirement": relationship["requirement"]
            }
            processed.setdefault(target_id, {"evolvesTo": [], "evolvesFrom": []})
            processed[target_id]["evolvesFrom"].append(reverse_relationship)

    return processed, errors


# ==========================================================
# SPECIES PROCESSING
# ==========================================================

def process_species(species):

    processed = {}
    skipped_placeholders = 0

    for species_id, entry in species.items():

        text_data = entry.get("textData", {})

        # Ignore placeholder entries without a real Pokémon name.
        name = text_data.get("name", "")

        if not isinstance(name, str) or name.strip() == "-----":
            skipped_placeholders += 1
            continue

        result = {
            "id": species_id,
            "textData": text_data,
            "speciesData": entry.get("speciesData", {}),
            "metricsData": entry.get("metricsData", {})
        }

        species_data = result["speciesData"]

        # Calculate base stat total.
        base_stats = species_data.get("baseStats", {})

        if isinstance(base_stats, dict):

            result["baseStatTotal"] = sum(
                value
                for value in base_stats.values()
                if isinstance(value, int)
                and not isinstance(value, bool)
            )

        processed[species_id] = result

    print(f"Placeholder entries skipped: {skipped_placeholders}")

    return processed


# ==========================================================
# LEARNSET LOADING
# ==========================================================

def load_learnsets():

    print("\nLoading learnsets...")

    if not INPUT_LEARNSETS.exists():
        raise FileNotFoundError(
            f"Learnsets file not found: {INPUT_LEARNSETS}"
        )

    with open(INPUT_LEARNSETS, "r", encoding="utf-8") as file:
        data = json.load(file)

    if not isinstance(data, dict):
        raise ValueError("Invalid learnsets.json format")

    print(f"Loaded {len(data)} Pokémon.")

    return data


# ==========================================================
# LEARNSET PROCESSING
# ==========================================================

def process_learnsets(data):

    normalized = {}
    move_index = defaultdict(lambda: defaultdict(list))

    category_counts = Counter()
    errors = []

    for species, learnset in data.items():

        if not isinstance(learnset, dict):
            errors.append(f"{species}: Invalid learnset")
            continue

        normalized[species] = {}

        for category in CATEGORIES:

            moves = learnset.get(category, [])

            if not isinstance(moves, list):

                errors.append(
                    f"{species}: Invalid {category}"
                )

                normalized[species][category] = []
                continue

            normalized[species][category] = []

            for entry in moves:

                if category == "LevelMoves":

                    if not isinstance(entry, dict):
                        errors.append(
                            f"{species}: Invalid level move"
                        )
                        continue

                    level = entry.get("Level")
                    move = entry.get("Move")

                    if (
                        not isinstance(level, int)
                        or isinstance(level, bool)
                        or level < 0
                    ):
                        errors.append(
                            f"{species}: Invalid level for {move}"
                        )
                        continue

                    if (
                        not isinstance(move, str)
                        or not move.startswith("MOVE_")
                    ):
                        errors.append(
                            f"{species}: Invalid move identifier"
                        )
                        continue

                    normalized[species][category].append({
                        "Level": level,
                        "Move": move
                    })

                    move_index[move][category].append({
                        "Species": species,
                        "Level": level
                    })

                else:

                    if (
                        not isinstance(entry, str)
                        or not entry.startswith("MOVE_")
                    ):
                        errors.append(
                            f"{species}: Invalid entry in {category}"
                        )
                        continue

                    normalized[species][category].append(entry)

                    move_index[entry][category].append({
                        "Species": species
                    })

                category_counts[category] += 1

    return normalized, move_index, category_counts, errors


# ==========================================================
# CROSS-DATASET VALIDATION
# ==========================================================

def validate_datasets(species, learnsets):

    species_ids = set(species)
    learnset_ids = set(learnsets)

    missing_species = sorted(learnset_ids - species_ids)
    missing_learnsets = sorted(species_ids - learnset_ids)

    print("\n========== DATASET VALIDATION ==========")

    print(f"Species without a learnset: {len(missing_learnsets)}")
    print(f"Learnsets without a species definition: {len(missing_species)}")

    if missing_species:

        print("\nMissing species definitions:")

        for species_id in missing_species:
            print(f"  WARNING: {species_id}")

    if missing_learnsets:

        print("\nMissing learnsets:")

        for species_id in missing_learnsets:
            print(f"  WARNING: {species_id}")

    return {
        "missingSpeciesDefinitions": missing_species,
        "missingLearnsets": missing_learnsets
    }


# ==========================================================
# EXPORT DATA
# ==========================================================

def export_json(filename, data):

    output_path = OUTPUT_DIR / filename

    with open(output_path, "w", encoding="utf-8") as file:

        json.dump(
            data,
            file,
            indent=2,
            ensure_ascii=False
        )

        file.write("\n")


def export_data(
    species,
    normalized,
    move_index,
    evolutions,
    report
):

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    print("\nExporting generated files...")

    export_json("species.json", species)

    export_json("learnsets.json", normalized)

    export_json("evolutions.json", evolutions)

    # Convert nested defaultdicts into normal dictionaries.
    move_index = {
        move: {
            category: sorted(
                entries,
                key=lambda entry: (
                    entry["Species"],
                    entry.get("Level", -1)
                )
            )
            for category, entries in sorted(categories.items())
        }
        for move, categories in sorted(move_index.items())
    }

    export_json("move_index.json", move_index)

    export_json("report.json", report)

    print("Export completed.")


# ==========================================================
# HTML VIEWER GENERATION
# ==========================================================

def generate_html_viewer(species, learnsets, evolutions):

    print("\nGenerating HTML viewer...")

    output_path = OUTPUT_DIR / "learnset_viewer.html"

    # Combine species and learnset data into one embedded dataset.
    viewer_data = {
        "species": species,
        "learnsets": learnsets,
        "evolutions": evolutions
    }

    embedded_data = json.dumps(
        viewer_data,
        ensure_ascii=False
    )

    # Prevent embedded data from accidentally closing the script tag.
    embedded_data = (
        embedded_data
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )

    html = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>HG Engine - Learnset Viewer</title>

<style>
:root {
    --background: #10141d;
    --panel: #1a2230;
    --panel-light: #232e3e;
    --border: #303c4e;
    --text: #edf2f7;
    --muted: #9baabd;
    --accent: #69a9ff;
    --accent-soft: #243f62;
}

* {
    box-sizing: border-box;
}

body {
    margin: 0;
    background: var(--background);
    color: var(--text);
    font-family: Arial, Helvetica, sans-serif;
}

header {
    padding: 24px 32px;
    border-bottom: 1px solid var(--border);
    background: var(--panel);
}

header h1 {
    margin: 0;
    font-size: 25px;
}

header p {
    margin: 6px 0 0;
    color: var(--muted);
    font-size: 13px;
}

.container {
    display: grid;
    grid-template-columns: 280px 1fr;
    min-height: calc(100vh - 90px);
}

.sidebar {
    padding: 20px;
    border-right: 1px solid var(--border);
    background: var(--panel);
}

.sidebar h2 {
    margin-top: 0;
    font-size: 16px;
}

#search {
    width: 100%;
    padding: 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    outline: none;
    background: var(--background);
    color: var(--text);
    font-size: 14px;
}

#search:focus {
    border-color: var(--accent);
}

#pokemon-list {
    margin-top: 15px;
    max-height: calc(100vh - 200px);
    overflow-y: auto;
}

.pokemon-item {
    display: block;
    width: 100%;
    padding: 11px 12px;
    border: none;
    border-radius: 7px;
    background: transparent;
    color: var(--text);
    text-align: left;
    cursor: pointer;
    font-size: 14px;
}

.pokemon-item:hover {
    background: var(--panel-light);
}

.pokemon-item.active {
    background: var(--accent-soft);
    color: var(--accent);
}

main {
    padding: 32px;
    min-width: 0;
}

.profile-header {
    margin-bottom: 25px;
}

.profile-header h2 {
    margin: 0;
    font-size: 32px;
}

.species-id {
    margin-top: 6px;
    color: var(--muted);
    font-size: 12px;
}

.classification {
    margin-top: 12px;
    color: var(--muted);
}

.types {
    display: flex;
    gap: 8px;
    margin-top: 15px;
    flex-wrap: wrap;
}

.type {
    padding: 6px 12px;
    border-radius: 20px;
    background: var(--accent-soft);
    color: var(--accent);
    font-size: 12px;
    font-weight: bold;
}

.description {
    margin-top: 20px;
    max-width: 700px;
    color: var(--muted);
    line-height: 1.6;
    white-space: pre-line;
}

.panel {
    margin-top: 24px;
    padding: 22px;
    border: 1px solid var(--border);
    border-radius: 12px;
    background: var(--panel);
}

.panel h3 {
    margin: 0 0 18px;
    font-size: 17px;
}

.stats-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 18px 30px;
}

.stat-row {
    min-width: 0;
}

.stat-heading {
    display: flex;
    justify-content: space-between;
    margin-bottom: 7px;
    font-size: 13px;
}

.stat-value {
    color: var(--muted);
}

.stat-bar {
    height: 7px;
    overflow: hidden;
    border-radius: 10px;
    background: var(--background);
}

.stat-fill {
    height: 100%;
    border-radius: 10px;
    background: var(--accent);
}

.stat-total {
    margin-top: 20px;
    padding-top: 15px;
    border-top: 1px solid var(--border);
    color: var(--muted);
    font-size: 14px;
}

.details-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 18px;
}

.detail-label {
    color: var(--muted);
    font-size: 12px;
}

.detail-value {
    margin-top: 6px;
    font-size: 14px;
}

.empty {
    padding: 20px;
    color: var(--muted);
    text-align: center;
}


.learnset-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    flex-wrap: wrap;
    margin-bottom: 18px;
}
#learnset-search {
    width: min(100%, 320px);
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    outline: none;
    background: var(--background);
    color: var(--text);
    font-size: 13px;
}
#learnset-search:focus { border-color: var(--accent); }
.learnset-category { margin-top: 22px; }
.learnset-category:first-child { margin-top: 0; }
.learnset-category h4 {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin: 0 0 12px;
    font-size: 14px;
}
.move-count {
    color: var(--muted);
    font-size: 11px;
    font-weight: normal;
}
.move-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
}
.move-table th, .move-table td {
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    text-align: left;
}
.move-table th {
    color: var(--muted);
    font-size: 11px;
    font-weight: normal;
    text-transform: uppercase;
    letter-spacing: .04em;
}
.move-table tr:last-child td { border-bottom: none; }
.move-level {
    width: 76px;
    color: var(--accent);
    font-weight: bold;
    white-space: nowrap;
}
.move-list {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
}
.move-chip {
    display: inline-block;
    padding: 7px 10px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--panel-light);
    font-size: 12px;
}
.learnset-empty {
    padding: 12px 0;
    color: var(--muted);
    font-size: 13px;
}


.evolution-group { margin-top: 18px; }
.evolution-group:first-child { margin-top: 0; }
.evolution-group h4 {
    margin: 0 0 10px;
    color: var(--muted);
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: .05em;
}
.evolution-list { display: grid; gap: 8px; }
.evolution-entry {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 12px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--panel-light);
}
.evolution-link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font: inherit;
    font-weight: bold;
    text-align: left;
    cursor: pointer;
}
.evolution-link:hover { text-decoration: underline; }
.evolution-requirement {
    color: var(--muted);
    font-size: 12px;
    text-align: right;
}
@media (max-width: 520px) {
    .evolution-entry { align-items: flex-start; flex-direction: column; }
    .evolution-requirement { text-align: left; }
}

@media (max-width: 750px) {
    .container {
        grid-template-columns: 1fr;
    }

    .sidebar {
        border-right: none;
        border-bottom: 1px solid var(--border);
    }

    #pokemon-list {
        max-height: 220px;
    }

    main {
        padding: 22px;
    }
}

@media (max-width: 450px) {
    .stats-grid,
    .details-grid {
        grid-template-columns: 1fr;
    }
}
</style>
</head>

<body>

<header>
    <h1>HG Engine Learnset Viewer</h1>
    <p>Pokémon database and learnset reference</p>
</header>

<div class="container">

    <aside class="sidebar">
        <h2>Pokémon</h2>

        <input
            type="search"
            id="search"
            placeholder="Search Pokémon..."
            autocomplete="off"
        >

        <div id="pokemon-list"></div>
    </aside>

    <main id="profile">
        <div class="empty">Select a Pokémon to get started.</div>
    </main>

</div>

<script id="viewer-data" type="application/json">
__POKEMON_DATA__
</script>

<script>
const data = JSON.parse(
    document.getElementById("viewer-data").textContent
);

const species = data.species;
const learnsets = data.learnsets;
const evolutions = data.evolutions || {};

const pokemon = Object.values(species).sort((a, b) =>
    (a.textData.name || a.id).localeCompare(
        b.textData.name || b.id
    )
);

const searchInput = document.getElementById("search");
const pokemonList = document.getElementById("pokemon-list");
const profile = document.getElementById("profile");

let selectedId = null;

function displayText(value) {
    return String(value ?? "").replace(/\\n/g, "\n");
}

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
    })[char]);
}

function readable(value) {
    return String(value ?? "")
        .replace(/^(TYPE_|ABILITY_|EGG_GROUP_)/, "")
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/\b\w/g, char => char.toUpperCase());
}

function renderPokemonList(filter = "") {

    const query = filter.trim().toLowerCase();

    const results = pokemon.filter(entry =>
        (entry.textData.name || "").toLowerCase().includes(query) ||
        entry.id.toLowerCase().includes(query)
    );

    pokemonList.innerHTML = "";

    if (results.length === 0) {
        pokemonList.innerHTML =
            '<div class="empty">No Pokémon found.</div>';
        return;
    }

    results.forEach(entry => {

        const button = document.createElement("button");

        button.className = "pokemon-item";
        button.textContent = entry.textData.name || entry.id;

        if (entry.id === selectedId) {
            button.classList.add("active");
        }

        button.addEventListener("click", () => {
            selectPokemon(entry.id);
        });

        pokemonList.appendChild(button);
    });
}

function renderStats(stats, total) {

    const statNames = {
        hp: "HP",
        attack: "Attack",
        defense: "Defense",
        spAttack: "Special Attack",
        spDefense: "Special Defense",
        speed: "Speed"
    };

    let html = '<div class="stats-grid">';

    Object.entries(statNames).forEach(([key, label]) => {

        const value = Number(stats[key] ?? 0);
        const percentage = Math.min(
            Math.max(value / 255 * 100, 0),
            100
        );

        html += `
            <div class="stat-row">
                <div class="stat-heading">
                    <span>${label}</span>
                    <span class="stat-value">${value}</span>
                </div>
                <div class="stat-bar">
                    <div class="stat-fill"
                         style="width: ${percentage}%"></div>
                </div>
            </div>
        `;
    });

    html += "</div>";

    html += `
        <div class="stat-total">
            Base Stat Total: <strong>${Number(total ?? 0)}</strong>
        </div>
    `;

    return html;
}


function readableMove(moveId) {
    return String(moveId ?? "")
        .replace(/^MOVE_/, "")
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/\b\w/g, char => char.toUpperCase());
}

function renderLearnsets(speciesId, filter = "") {
    const learnset = learnsets[speciesId] || {};
    const query = filter.trim().toLowerCase();

    const categories = [
        { key: "LevelMoves", title: "Level-up Moves" },
        { key: "MachineMoves", title: "Machine Moves" },
        { key: "EggMoves", title: "Egg Moves" },
        { key: "TutorMoves", title: "Tutor Moves" }
    ];

    let totalMoves = 0;
    categories.forEach(category => {
        const entries = Array.isArray(learnset[category.key])
            ? learnset[category.key] : [];
        totalMoves += entries.length;
    });

    let html = `
        <div class="learnset-toolbar">
            <span class="detail-label">${totalMoves} moves listed</span>
            <input
                type="search"
                id="learnset-search"
                placeholder="Filter this Pokémon's moves..."
                value="${escapeHTML(filter)}"
                autocomplete="off"
            >
        </div>
    `;

    categories.forEach(category => {
        const entries = Array.isArray(learnset[category.key])
            ? learnset[category.key] : [];

        const filtered = entries.filter(entry => {
            const moveId = category.key === "LevelMoves"
                ? entry?.Move : entry;
            const moveName = readableMove(moveId).toLowerCase();
            return !query ||
                moveName.includes(query) ||
                String(moveId ?? "").toLowerCase().includes(query) ||
                (category.key === "LevelMoves" &&
                 String(entry?.Level ?? "").includes(query));
        });

        html += `
            <section class="learnset-category">
                <h4>
                    ${category.title}
                    <span class="move-count">${filtered.length}${query ? ` / ${entries.length}` : ""}</span>
                </h4>
        `;

        if (filtered.length === 0) {
            html += `<div class="learnset-empty">${
                entries.length === 0
                    ? "No moves listed in this category."
                    : "No matching moves."
            }</div>`;
        } else if (category.key === "LevelMoves") {
            html += `
                <table class="move-table">
                    <thead><tr><th>Level</th><th>Move</th></tr></thead>
                    <tbody>
            `;
            filtered.forEach(entry => {
                html += `
                    <tr>
                        <td class="move-level">${escapeHTML(entry.Level)}</td>
                        <td>${escapeHTML(readableMove(entry.Move))}</td>
                    </tr>
                `;
            });
            html += `</tbody></table>`;
        } else {
            html += `<div class="move-list">`;
            filtered.forEach(moveId => {
                html += `<span class="move-chip">${escapeHTML(readableMove(moveId))}</span>`;
            });
            html += `</div>`;
        }

        html += `</section>`;
    });

    return html;
}


function renderEvolutions(speciesId) {
    const evolution = evolutions[speciesId] || {};

    const sections = [
        { key: "evolvesFrom", title: "Evolves From" },
        { key: "evolvesTo", title: "Evolves Into" }
    ];

    let html = "";

    sections.forEach(section => {
        const entries = Array.isArray(evolution[section.key])
            ? evolution[section.key] : [];

        // Omit the entire section when this Pokémon has no relationships
        // in that direction (for example, no pre-evolution).
        if (entries.length === 0) return;

        html += `<div class="evolution-group">
            <h4>${section.title}</h4>
            <div class="evolution-list">`;

        entries.forEach(entry => {
            const target = species[entry.species];
            const targetName = target?.textData?.name || entry.species;
            html += `
                <div class="evolution-entry">
                    <button class="evolution-link" type="button" data-species-id="${escapeHTML(entry.species)}">
                        ${escapeHTML(targetName)}
                    </button>
                    <span class="evolution-requirement">${escapeHTML(entry.requirement || "Unknown requirement")}</span>
                </div>
            `;
        });

        html += `</div></div>`;
    });

    // If neither direction has entries, omit the Evolution section content.
    return html;
}

function selectPokemon(speciesId) {

    const entry = species[speciesId];

    if (!entry) return;

    selectedId = speciesId;

    renderPokemonList(searchInput.value);

    const text = entry.textData || {};
    const details = entry.speciesData || {};
    const metrics = entry.metricsData || {};

    const types = details.types || [];
    const abilities = details.abilities || [];
    const eggGroups = details.eggGroups || [];

    const typeHTML = types.map(type =>
        `<span class="type">${escapeHTML(readable(type))}</span>`
    ).join("");

    const abilityText = abilities
        .filter(value => value && value !== "ABILITY_NONE")
        .map(readable)
        .join(", ") || "None listed";

    const eggGroupText = eggGroups
        .map(readable)
        .join(", ") || "None listed";

    const statsHTML = renderStats(
        details.baseStats || {},
        entry.baseStatTotal
    );

    const height = metrics.heightDecimetres !== undefined
        ? `${metrics.heightDecimetres} dm`
        : (text.height || "Unknown");

    const weight = metrics.weightHectograms !== undefined
        ? `${metrics.weightHectograms} hg`
        : (text.weight || "Unknown");

    profile.innerHTML = `
        <section class="profile-header">

            <h2>${escapeHTML(text.name || speciesId)}</h2>

            <div class="types">
                ${typeHTML}
            </div>

            <div class="classification">
                ${escapeHTML(text.classification || "")}
            </div>

            <div class="description">
                ${escapeHTML(displayText(text.pokedexEntry || ""))}
            </div>

        </section>

        <section class="panel">
            <h3>Base Stats</h3>
            ${statsHTML}
        </section>

        <section class="panel">
            <h3>Pokémon Information</h3>

            <div class="details-grid">

                <div>
                    <div class="detail-label">Height</div>
                    <div class="detail-value">
                        ${escapeHTML(text.height || height)}
                    </div>
                </div>

                <div>
                    <div class="detail-label">Weight</div>
                    <div class="detail-value">
                        ${escapeHTML(text.weight || weight)}
                    </div>
                </div>

                <div>
                    <div class="detail-label">Abilities</div>
                    <div class="detail-value">
                        ${escapeHTML(abilityText)}
                    </div>
                </div>

                <div>
                    <div class="detail-label">Egg Groups</div>
                    <div class="detail-value">
                        ${escapeHTML(eggGroupText)}
                    </div>
                </div>

                <div>
                    <div class="detail-label">Base Friendship</div>
                    <div class="detail-value">
                        ${escapeHTML(details.baseFriendship ?? "Unknown")}
                    </div>
                </div>

                <div>
                    <div class="detail-label">Hatch Cycles</div>
                    <div class="detail-value">
                        ${escapeHTML(details.hatchCycles ?? "Unknown")}
                    </div>
                </div>

            </div>
        </section>

        <section class="panel">
            <h3>Evolution</h3>
            ${renderEvolutions(speciesId)}
        </section>

        <section class="panel">
            <h3>Learnset</h3>
            <div id="learnset-content">
                ${renderLearnsets(speciesId)}
            </div>
        </section>
    `;
}

profile.addEventListener("click", event => {
    const button = event.target.closest("[data-species-id]");
    if (button) {
        const targetId = button.getAttribute("data-species-id");
        if (targetId && species[targetId]) {
            selectPokemon(targetId);
        }
    }
});

searchInput.addEventListener("input", () => {
    renderPokemonList(searchInput.value);
});

profile.addEventListener("input", event => {
    if (event.target && event.target.id === "learnset-search" && selectedId) {
        const content = document.getElementById("learnset-content");
        if (content) {
            content.innerHTML = renderLearnsets(selectedId, event.target.value);
            const nextSearch = document.getElementById("learnset-search");
            if (nextSearch) {
                nextSearch.focus();
                nextSearch.setSelectionRange(
                    nextSearch.value.length,
                    nextSearch.value.length
                );
            }
        }
    }
});

renderPokemonList();

// Select the first Pokémon when the viewer opens.
if (pokemon.length > 0) {
    selectPokemon(pokemon[0].id);
}
</script>

</body>
</html>
"""

    html = html.replace("__POKEMON_DATA__", embedded_data)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    output_path.write_text(
        html,
        encoding="utf-8"
    )

    print(f"HTML viewer generated: {output_path}")

# ==========================================================
# STATISTICS
# ==========================================================

def display_statistics(
    species,
    normalized,
    move_index,
    category_counts,
    species_errors,
    learnset_errors,
    evolution_errors,
    evolution_relationship_count,
    validation
):

    print("\n========== LEARNSET VIEWER REPORT ==========")

    print(f"Species parsed: {len(species)}")
    print(f"Learnsets processed: {len(normalized)}")
    print(f"Unique moves: {len(move_index)}")
    print(f"Evolution relationships: {evolution_relationship_count}")

    print("\nMove categories:")

    for category in CATEGORIES:

        print(
            f"  {category}: {category_counts[category]}"
        )

    print("\nValidation:")

    print(f"Species parsing errors: {len(species_errors)}")
    print(f"Learnset validation errors: {len(learnset_errors)}")
    print(f"Evolution parsing/processing errors: {len(evolution_errors)}")

    print(
        "Species missing definitions: "
        f"{len(validation['missingSpeciesDefinitions'])}"
    )

    print(
        "Species missing learnsets: "
        f"{len(validation['missingLearnsets'])}"
    )

    if species_errors:

        print("\nSpecies parsing warnings:")

        for error in species_errors:
            print(f"  WARNING: {error}")

    if learnset_errors:

        print("\nLearnset warnings:")

        for error in learnset_errors:
            print(f"  WARNING: {error}")

    if evolution_errors:

        print("\nEvolution warnings:")

        for error in evolution_errors:
            print(f"  WARNING: {error}")

    print("\nOutput directory:")
    print(OUTPUT_DIR)


# ==========================================================
# MAIN
# ==========================================================

def main():

    # Load source data.
    raw_species, species_errors = load_species()

    raw_learnsets = load_learnsets()

    raw_evolutions, evolution_parse_errors = load_evolutions()

    # Process species.
    species = process_species(raw_species)

    # Process learnsets.
    (
        normalized,
        move_index,
        category_counts,
        learnset_errors
    ) = process_learnsets(raw_learnsets)

    evolutions, evolution_processing_errors = process_evolutions(raw_evolutions)
    evolution_errors = evolution_parse_errors + evolution_processing_errors
    evolution_relationship_count = sum(
        len(entry["evolvesTo"]) for entry in evolutions.values()
    )

    # Validate cross-dataset consistency.
    validation = validate_datasets(
        species,
        normalized
    )

    # Generate report.
    report = {
        "speciesCount": len(species),
        "learnsetCount": len(normalized),
        "uniqueMoveCount": len(move_index),
        "evolutionRelationshipCount": evolution_relationship_count,
        "categoryCounts": dict(category_counts),
        "speciesErrors": species_errors,
        "learnsetErrors": learnset_errors,
        "evolutionErrors": evolution_errors,
        "validation": validation
    }

    # Export everything.
    export_data(
        species,
        normalized,
        move_index,
        evolutions,
        report
    )

    # Generate the standalone HTML viewer.
    generate_html_viewer(
        species,
        normalized,
        evolutions
    )
    
    # Display report.
    display_statistics(
        species,
        normalized,
        move_index,
        category_counts,
        species_errors,
        learnset_errors,
        evolution_errors,
        evolution_relationship_count,
        validation
    )


if __name__ == "__main__":

    try:
        main()

    except Exception as error:

        print(f"\nERROR: {error}")

        import traceback
        traceback.print_exc()

    input("\nPress ENTER to exit...")
