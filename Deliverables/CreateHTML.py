import base64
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
INPUT_MOVES = PROJECT_ROOT / "data" / "Moves.c"
GRAPHICS_DIR = SCRIPT_DIR / "graphics"
INPUT_MACHINE_MOVES = PROJECT_ROOT / "data" / "MachineMoves.c"
INPUT_POKEDEX_SORT = PROJECT_ROOT / "data" / "PokedexSort.c"
INPUT_APPEARANCE_ORDER = SCRIPT_DIR / "order_of_appearance.txt"
SPRITES_DIR = PROJECT_ROOT / "data" / "graphics" / "sprites"
INPUT_ENCOUNTERS = PROJECT_ROOT / "data" / "Encounters.c"

# Keep generated files beside this script in Deliverables/.
OUTPUT_DIR = SCRIPT_DIR

CATEGORIES = [
    "LevelMoves",
    "MachineMoves",
    "EggMoves",
    "TutorMoves"
]

SPECIAL_POWER_EFFECTS = {
    "MOVE_EFFECT_ONE_HIT_KO": "OHKO",
}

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

def format_encounter_location(encounter_id):
    """Convert an encounter table identifier into a readable location name."""

    # Remove ENCDATA_ and the first identifier segment.
    match = re.match(
        r"^ENCDATA_[^_]+_(.+)$",
        encounter_id
    )

    if not match:
        return encounter_id

    location = match.group(1)

    # Ignore unused encounter tables.
    if "UNUSED" in location.upper():
        return None

    # Replace underscores with spaces and capitalize each word.
    location = location.replace("_", " ").lower()
    location = location.title()

    return location

def extract_c_block(text, opening_brace):
    """Extract a C block, including nested braces."""

    depth = 0

    for index in range(opening_brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1

            if depth == 0:
                return text[opening_brace + 1:index]

    return ""


def get_encounter_array(block, field_name):
    """Extract the contents of a named C array using brace matching."""

    match = re.search(
        rf"\.{re.escape(field_name)}\s*=\s*\{{",
        block
    )

    if not match:
        return []

    opening_brace = match.end() - 1
    contents, _ = extract_brace_block(block, opening_brace)

    return re.findall(
        r"SPECIES_[A-Z0-9_]+|\b\d+\b",
        contents
    )


def parse_encounters(path):
    """Parse Encounters.c into a reverse Pokémon encounter index."""

    print("\nLoading Pokémon encounters...")

    text = path.read_text(encoding="utf-8")

    encounters = defaultdict(list)
    tables_loaded = 0
    skipped_tables = 0

    table_pattern = re.compile(
        r"\[(ENCDATA_[A-Z0-9_]+)\]\s*=\s*\{"
    )

    def add_encounter(
        species_id,
        location,
        method,
        time=None,
        min_level=None,
        max_level=None,
        rate=None,
        slot=None
    ):
        if species_id == "SPECIES_NONE":
            return

        encounters[species_id].append({
            "location": location,
            "method": method,
            "time": time,
            "minLevel": min_level,
            "maxLevel": max_level,
            "rate": rate,
            "slot": slot
        })

    for match in table_pattern.finditer(text):

        encounter_id = match.group(1)

        location = format_encounter_location(encounter_id)

        if location is None:
            skipped_tables += 1
            continue

        opening_brace = match.end() - 1
        block = extract_c_block(text, opening_brace)

        if not block:
            print(f"WARNING: Could not read {encounter_id}")
            continue

        tables_loaded += 1

        # Read encounter rates.
        rates = {}

        for field in (
            "rateWalk",
            "rateSurf",
            "rateRockSmash",
            "rateOldRod",
            "rateGoodRod",
            "rateSuperRod"
        ):
            rate_match = re.search(
                rf"\.{field}\s*=\s*(\d+)",
                block
            )

            rates[field] = (
                int(rate_match.group(1))
                if rate_match else 0
            )

        # Walking encounters: levels correspond to the same
        # slot in each morning, day, and night species array.
        levels = get_encounter_array(block, "levels")

        for time_name, field_name in (
            ("Morning", "speciesMorning"),
            ("Day", "speciesDay"),
            ("Night", "speciesNight")
        ):
            species_list = get_encounter_array(block, field_name)

            for index, species_id in enumerate(species_list):

                if index >= len(levels):
                    continue

                level = int(levels[index])

                if level <= 0:
                    continue

                add_encounter(
                    species_id,
                    location,
                    "Walking",
                    time=time_name,
                    min_level=level,
                    max_level=level,
                    rate=rates["rateWalk"],
                    slot=index + 1
                )

        # Fishing, surfing, and Rock Smash encounter slots.
        slot_fields = (
            ("surfSlots", "Surfing", "rateSurf"),
            ("rockSmashSlots", "Rock Smash", "rateRockSmash"),
            ("oldRodSlots", "Old Rod", "rateOldRod"),
            ("goodRodSlots", "Good Rod", "rateGoodRod"),
            ("superRodSlots", "Super Rod", "rateSuperRod")
        )

        for field_name, method, rate_field in slot_fields:

            array_match = re.search(
                rf"\.{re.escape(field_name)}\s*=\s*\{{",
                block
            )

            if not array_match:
                continue

            opening_brace = array_match.end() - 1
            slots_block, _ = extract_brace_block(block, opening_brace)

            slots = re.findall(
                r"\{\s*(\d+)\s*,\s*(\d+)\s*,\s*"
                r"(SPECIES_[A-Z0-9_]+)\s*\}",
                slots_block
            )

            for index, slot_data in enumerate(slots):

                min_level, max_level, species_id = slot_data

                add_encounter(
                    species_id,
                    location,
                    method,
                    min_level=int(min_level),
                    max_level=int(max_level),
                    rate=rates[rate_field],
                    slot=index + 1
                )

        # Hoenn and Sinnoh Sound encounters.
        for field_name, method in (
            ("hoennSoundSpecies", "Hoenn Sound"),
            ("sinnohSoundSpecies", "Sinnoh Sound")
        ):
            species_list = get_encounter_array(block, field_name)

            for index, species_id in enumerate(species_list):
                if species_id.startswith("SPECIES_"):
                    add_encounter(
                        species_id,
                        location,
                        method,
                        slot=index + 1
                    )

        # Special swarm and fishing encounters.
        for field_name, method in (
            ("landSwarm", "Land Swarm"),
            ("surfSwarm", "Surf Swarm"),
            ("nightFish", "Night Fishing"),
            ("fishSwarm", "Fishing Swarm")
        ):
            swarm_match = re.search(
                rf"\.{field_name}\s*=\s*(SPECIES_[A-Z0-9_]+)",
                block
            )

            if swarm_match:
                add_encounter(
                    swarm_match.group(1),
                    location,
                    method
                )

    result = dict(encounters)

    print(f"Encounter tables loaded: {tables_loaded}")
    print(f"Unused tables skipped: {skipped_tables}")
    print(f"Pokémon with encounters: {len(result)}")

    return result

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
    - Integers (decimal and hexadecimal)
    - Floating-point numbers
    - Enum identifiers
    - Bitwise-OR expressions
    - C ternary expressions (preserved as text)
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

        # Otherwise, treat this as an array.
        return [
            parse_c_value(part)
            for part in parts
        ]

    # String literal
    if value.startswith('"'):
        return parse_c_string(value)

    # Remove fully enclosing parentheses.
    # Example: ((100)) becomes 100.
    def strip_outer_parentheses(text):
        while text.startswith("(") and text.endswith(")"):
            depth = 0
            in_string = False
            escaped = False
            encloses_all = True

            for index, char in enumerate(text):

                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue

                if char == '"':
                    in_string = True
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1

                    if depth == 0 and index != len(text) - 1:
                        encloses_all = False
                        break

            if encloses_all and depth == 0:
                text = text[1:-1].strip()
            else:
                break

        return text

    value = strip_outer_parentheses(value)

    # Hexadecimal integer
    if re.fullmatch(r"-?0[xX][0-9A-Fa-f]+", value):
        return int(value, 0)

    # Decimal integer
    if re.fullmatch(r"-?\d+", value):
        return int(value)

    # Floating-point number
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)

    # Bitwise-OR expressions
    if re.fullmatch(
        r"[A-Za-z_]\w*(?:\s*\|\s*[A-Za-z_]\w*)+",
        value
    ):
        return value

    # Ternary expressions: preserve as text.
    # We do not evaluate build-time C conditions.
    if "?" in value and ":" in value:
        return value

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


def describe_evolution(method, parameter, moves=None):
    """Turn an evolution enum and parameter into a concise UI requirement."""

    if method == "EVO_LEVEL":
        return f"Level {parameter}"

    if method == "EVO_TRADE":
        return "Trade"

    if method == "EVO_STONE":
        item_name = readable_identifier(parameter, prefixes=("ITEM_",))
        return f"Use Item: {item_name}"

    # Display actual move names instead of MOVE_ identifiers.
    if isinstance(parameter, str) and parameter.startswith("MOVE_"):
        move_name = moves.get(parameter, {}).get("name") if moves else None
        if not move_name:
            move_name = readable_identifier(parameter, prefixes=("MOVE_",))
        return f"Has Move: {move_name}"

    method_name = readable_identifier(method, prefixes=("EVO_",))

    if isinstance(parameter, str) and parameter.startswith("ITEM_"):
        parameter_name = readable_identifier(parameter, prefixes=("ITEM_",))
        return f"{method_name}: {parameter_name}"

    if isinstance(parameter, str) and parameter.startswith("TYPE_"):
        parameter = readable_identifier(parameter, prefixes=("TYPE_",))

    if parameter not in (None, 0, "0", ""):
        return f"{method_name}: {parameter}"

    return method_name or "Unknown method"


def process_evolutions(raw_evolutions, moves=None):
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
                "requirement": describe_evolution(method, parameter, moves)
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

CHAMPIONS_CONFIG_NAMES = [
    "CHAMPIONS_POWER_CHANGES",
    "CHAMPIONS_TYPE_CHANGES",
    "CHAMPIONS_ACC_CHANGES",
    "CHAMPIONS_PP_CHANGES",
    "CHAMPIONS_EFFECT_CHANCE_CHANGES",
]


def load_champions_config(path):
    """Read Champions configuration flags from Moves.c."""
    config = {}

    with path.open("r", encoding="utf-8") as file:
        for line in file:
            match = re.match(
                r"^\s*#define\s+(CHAMPIONS_[A-Z_]+)\s+([01])\b",
                line
            )

            if match:
                name = match.group(1)
                value = int(match.group(2))

                if name in CHAMPIONS_CONFIG_NAMES:
                    config[name] = value

    missing = [
        name for name in CHAMPIONS_CONFIG_NAMES
        if name not in config
    ]

    if missing:
        raise ValueError(
            "Missing Champions configuration definitions: "
            + ", ".join(missing)
        )

    print("Champions configuration:")
    for name, value in config.items():
        print(f"  {name}: {value}")

    return config


def strip_outer_parentheses(value):
    """Remove a pair of parentheses enclosing the entire expression."""
    value = value.strip()

    while value.startswith("(") and value.endswith(")"):
        depth = 0
        encloses_entire_expression = True

        for index, character in enumerate(value):
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1

                if depth == 0 and index != len(value) - 1:
                    encloses_entire_expression = False
                    break

        if not encloses_entire_expression or depth != 0:
            break

        value = value[1:-1].strip()

    return value

def resolve_champions_value(value, config):
    """Resolve a Champions conditional expression using its config flag."""
    value = strip_outer_parentheses(str(value))

    depth = 0
    question_index = None
    colon_index = None

    for index, character in enumerate(value):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
        elif depth == 0:
            if character == "?" and question_index is None:
                question_index = index
            elif character == ":" and question_index is not None:
                colon_index = index
                break

    if question_index is None or colon_index is None:
        return value

    condition = value[:question_index].strip()
    true_value = value[question_index + 1:colon_index].strip()
    false_value = value[colon_index + 1:].strip()

    condition = strip_outer_parentheses(condition)

    if condition not in config:
        return value

    selected_value = (
        true_value if config[condition] else false_value
    )

    return resolve_champions_value(selected_value, config)

def resolve_champions_expression(value, champions_config):
    """
    Resolve a Champions ternary expression using the configured bool values.

    Example:
        (CHAMPIONS_POWER_CHANGES) ? (30) : (25)

    Returns:
        The selected value, or the original value if it is not a
        recognized conditional expression.
    """
    if not isinstance(value, str):
        return value

    value = value.strip()

    pattern = (
        r"^\(?\s*(CHAMPIONS_[A-Z_]+)\s*\)?"
        r"\s*\?\s*\(?\s*(.*?)\s*\)?"
        r"\s*:\s*\(?\s*(.*?)\s*\)?$"
    )

    match = re.match(pattern, value)

    if not match:
        return value

    config_name, true_value, false_value = match.groups()

    condition = champions_config.get(config_name, 0)

    selected_value = true_value if condition else false_value

    return selected_value.strip()


# ==========================================================
# MOVE DATA PARSER
# ==========================================================

def load_moves():
    """Parse move names, types, power, and accuracy from Moves.c."""

    champions_config = {
        "CHAMPIONS_POWER_CHANGES": 0,
        "CHAMPIONS_TYPE_CHANGES": 0,
        "CHAMPIONS_ACC_CHANGES": 0,
        "CHAMPIONS_PP_CHANGES": 0,
        "CHAMPIONS_EFFECT_CHANCE_CHANGES": 0,
    }

    print("\nLoading Moves.c...")

    if not INPUT_MOVES.exists():
        raise FileNotFoundError(f"Moves.c not found: {INPUT_MOVES}")

    source = remove_comments(INPUT_MOVES.read_text(encoding="utf-8"))
    moves = {}
    errors = []

    pattern = re.compile(r"\[\s*(MOVE_[A-Za-z0-9_]+)\s*\]\s*=\s*\{")
    matches = list(pattern.finditer(source))

    for match in matches:
        move_id = match.group(1)

        # MOVE_NONE is the table template, not a usable move.
        if move_id == "MOVE_NONE":
            continue

        try:
            opening_index = source.find("{", match.start())
            block, _ = extract_brace_block(source, opening_index)
            parsed = parse_c_value("{" + block + "}")

            if not isinstance(parsed, dict):
                raise ValueError("Move initializer is not a structure")

            names = parsed.get("names", {})
            data = parsed.get("data", {})

            if not isinstance(names, dict) or not isinstance(data, dict):
                raise ValueError("Move is missing its names or data structure")

            display_name = names.get("name")

            move_type = data.get("type")
            power = data.get("power")
            accuracy = data.get("accuracy")
            pp = data.get("pp")
            effect_chance = data.get("effectChance")

            move_category = data.get("split")
            move_effect = data.get("effect")

            # Resolve Champions-specific values
            move_type = resolve_champions_expression(move_type, champions_config)
            power = resolve_champions_expression(power, champions_config)
            accuracy = resolve_champions_expression(accuracy, champions_config)
            pp = resolve_champions_expression(pp, champions_config)
            effect_chance = resolve_champions_expression(
                effect_chance, champions_config
            )

            # Convert numeric properties
            power = int(power) if power is not None else 0
            accuracy = int(accuracy) if accuracy is not None else 0
            pp = int(pp) if pp is not None else 0
            effect_chance = int(effect_chance) if effect_chance is not None else 0

            if not isinstance(display_name, str) or not display_name.strip():
                display_name = readable_identifier(move_id, prefixes=("MOVE_",))

            if not isinstance(move_type, str) or not move_type.startswith("TYPE_"):
                raise ValueError(f"Invalid move type: {move_type!r}")

            if move_category not in (
                "SPLIT_PHYSICAL",
                "SPLIT_SPECIAL",
                "SPLIT_STATUS"
            ):
                raise ValueError(f"Invalid move category: {move_category!r}")

            moves[move_id] = {
                "id": move_id,
                "name": display_name.strip(),
                "type": move_type,
                "typeName": readable_identifier(move_type, prefixes=("TYPE_",)),
                "power": power,
                "powerDisplay": (
                    "OHKO"
                    if move_effect == "MOVE_EFFECT_ONE_HIT_KO"
                    else "—"
                    if power is None or power <= 1
                    else str(power)
                ),
                "accuracy": accuracy,
                "category": move_category,
                "categoryName": readable_identifier(
                    move_category,
                    prefixes=("SPLIT_",)
                ),
            }

        except Exception as error:
            errors.append(f"{move_id}: {error}")

    print(f"Move entries found: {len(matches)}")
    print(f"Moves successfully parsed: {len(moves)}")
    print(f"Move parsing errors: {len(errors)}")

    return moves, errors


def load_type_icons(moves):
    """Read optional type PNGs and return data URIs for standalone HTML."""

    icons = {}
    if not GRAPHICS_DIR.exists():
        print(f"Type graphics folder not found; using text labels only: {GRAPHICS_DIR}")
        return icons

    available_files = {
        file.stem.casefold(): file
        for file in GRAPHICS_DIR.iterdir()
        if file.is_file() and file.suffix.casefold() == ".png"
    }

    required_types = sorted({
        entry["typeName"] for entry in moves.values()
        if entry.get("typeName")
    })

    for type_name in required_types:
        image_path = available_files.get(type_name.casefold())
        if image_path is None:
            continue

        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        icons[f"TYPE_{type_name.upper().replace(' ', '_')}"] = (
            f"data:image/png;base64,{encoded}"
        )

    missing = [name for name in required_types if name.casefold() not in available_files]
    print(f"Type icons embedded: {len(icons)}")
    if missing:
        print("Type icons not found (text labels will be used): " + ", ".join(missing))

    return icons

def load_category_icons():
    """Read Physical, Special, and Status PNGs for the standalone viewer."""

    icons = {}

    if not GRAPHICS_DIR.exists():
        print(f"Graphics folder not found: {GRAPHICS_DIR}")
        return icons

    category_names = ["Physical", "Special", "Status"]

    available_files = {
        file.stem.casefold(): file
        for file in GRAPHICS_DIR.iterdir()
        if file.is_file() and file.suffix.casefold() == ".png"
    }

    for category in category_names:
        image_path = available_files.get(category.casefold())

        if image_path is None:
            print(f"Category graphic not found: {category}.png")
            continue

        encoded = base64.b64encode(
            image_path.read_bytes()
        ).decode("ascii")

        icons[category] = f"data:image/png;base64,{encoded}"

    print(f"Category graphics embedded: {len(icons)}")

    return icons

def load_pokemon_sprites(species):
    """Load available male/female front sprites for the standalone viewer."""

    print("\nLoading Pokémon sprites...")

    sprites = {}
    skipped = 0

    for species_id, entry in species.items():

        name = entry.get("textData", {}).get("name", "")

        if not isinstance(name, str) or not name.strip():
            continue

        # Handle special Pokémon folder names.
        pokemon_folder_name = name.strip().lower()

        special_folder_names = {
            "nidoran♀": "nidoran_f",
            "nidoran♂": "nidoran_m",
            "porygon-z": "porygon_z",
        }
        pokemon_folder_name = special_folder_names.get(
            pokemon_folder_name,
            pokemon_folder_name,
        )

        pokemon_folder = SPRITES_DIR / pokemon_folder_name

        gender_sprites = {}

        for gender in ("male", "female"):

            image_path = pokemon_folder / gender / "front.png"

            # Skip missing files and empty files.
            if not image_path.is_file() or image_path.stat().st_size == 0:
                skipped += 1
                continue

            try:
                image_bytes = image_path.read_bytes()

                # Validate the PNG signature.
                if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                    skipped += 1
                    continue

                # Read the PNG dimensions directly from its header.
                if len(image_bytes) < 24:
                    skipped += 1
                    continue

                width = int.from_bytes(image_bytes[16:20], "big")
                height = int.from_bytes(image_bytes[20:24], "big")

                if width != 160 or height != 80:
                    print(
                        f"WARNING: Unexpected sprite dimensions for "
                        f"{name} ({gender}): {width}x{height}"
                    )
                    skipped += 1
                    continue

                encoded = base64.b64encode(
                    image_bytes
                ).decode("ascii")

                gender_sprites[gender] = (
                    f"data:image/png;base64,{encoded}"
                )

            except OSError as error:
                print(f"WARNING: Could not read {image_path}: {error}")
                skipped += 1

        if gender_sprites:
            sprites[species_id] = gender_sprites

    male_count = sum(
        1 for entry in sprites.values() if "male" in entry
    )

    female_count = sum(
        1 for entry in sprites.values() if "female" in entry
    )

    print(f"Male sprites loaded: {male_count}")
    print(f"Female sprites loaded: {female_count}")
    print(f"Missing, empty, or invalid sprites skipped: {skipped}")

    return sprites

# ==========================================================
# SPECIES PROCESSING
# ==========================================================

def process_species(species):

    processed = {}
    skipped_placeholders = 0
    skipped_duplicate_forms = 0

    # Exclude redundant Arceus and Unown forms.
    EXCLUDED_SPECIES = {
        # Arceus forms
        "SPECIES_ARCEUS_FIGHTING",
        "SPECIES_ARCEUS_FLYING",
        "SPECIES_ARCEUS_POISON",
        "SPECIES_ARCEUS_GROUND",
        "SPECIES_ARCEUS_ROCK",
        "SPECIES_ARCEUS_BUG",
        "SPECIES_ARCEUS_GHOST",
        "SPECIES_ARCEUS_STEEL",
        "SPECIES_ARCEUS_FIRE",
        "SPECIES_ARCEUS_WATER",
        "SPECIES_ARCEUS_GRASS",
        "SPECIES_ARCEUS_ELECTRIC",
        "SPECIES_ARCEUS_PSYCHIC",
        "SPECIES_ARCEUS_ICE",
        "SPECIES_ARCEUS_DRAGON",
        "SPECIES_ARCEUS_DARK",
        "SPECIES_ARCEUS_FAIRY",

        # Unown forms
        "SPECIES_UNOWN_B",
        "SPECIES_UNOWN_C",
        "SPECIES_UNOWN_D",
        "SPECIES_UNOWN_E",
        "SPECIES_UNOWN_F",
        "SPECIES_UNOWN_G",
        "SPECIES_UNOWN_H",
        "SPECIES_UNOWN_I",
        "SPECIES_UNOWN_J",
        "SPECIES_UNOWN_K",
        "SPECIES_UNOWN_L",
        "SPECIES_UNOWN_M",
        "SPECIES_UNOWN_N",
        "SPECIES_UNOWN_O",
        "SPECIES_UNOWN_P",
        "SPECIES_UNOWN_Q",
        "SPECIES_UNOWN_R",
        "SPECIES_UNOWN_S",
        "SPECIES_UNOWN_T",
        "SPECIES_UNOWN_U",
        "SPECIES_UNOWN_V",
        "SPECIES_UNOWN_W",
        "SPECIES_UNOWN_X",
        "SPECIES_UNOWN_Y",
        "SPECIES_UNOWN_Z",
        "SPECIES_UNOWN_EXCLAMATION",
        "SPECIES_UNOWN_QUESTION",

        "SPECIES_BAD_EGG",
        "SPECIES_BURMY_SANDY",
        "SPECIES_BURMY_TRASH",
        "SPECIES_EGG",
        "SPECIES_PICHU_SPIKY_EAR",
    }

    for species_id, entry in species.items():

        # Skip redundant forms.
        if species_id in EXCLUDED_SPECIES:
            skipped_duplicate_forms += 1
            continue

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
    print(f"Redundant forms skipped: {skipped_duplicate_forms}")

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

def load_national_dex_order(path):
    source = path.read_text(encoding="utf-8")

    match = re.search(
        r"sPokedexSort_NationalNum\s*\[\s*\]\s*=\s*\{(.*?)\};",
        source,
        re.DOTALL
    )

    if not match:
        raise ValueError("Could not find sPokedexSort_NationalNum in PokedexSort.c")

    species_order = re.findall(
        r"SPECIES_[A-Z0-9_]+",
        match.group(1)
    )

    # Return the complete National Pokédex order. The first 251 entries are
    # used to identify the original Kanto/Johto evolutionary families.
    if "SPECIES_CELEBI" not in species_order:
        raise ValueError("SPECIES_CELEBI was not found in the National Pokédex list.")

    return species_order


# Pokémon appearance order is read from order_of_appearance.txt beside this script.
def load_appearance_order(path):
    if not path.is_file():
        raise FileNotFoundError(
            f"Appearance order file not found: {path}\n"
            "Create order_of_appearance.txt beside CreateHTML.py, with one Pokémon name per line."
        )
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def normalize_pokemon_name(name):
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def build_viewer_dex_order(national_dex_order, species, raw_evolutions, appearance_order_names):
    """Order all members of evolutionary families rooted in Gen 1 or Gen 2."""
    # National Dex #1-#251 are the Kanto and Johto origin species.
    original_kanto_johto = set(national_dex_order[:251])

    # Build an undirected graph so every branch and later-generation evolution
    # in a family is included, regardless of evolution direction.
    neighbors = defaultdict(set)
    for species_id, entries in raw_evolutions.items():
        for entry in entries:
            if not isinstance(entry, list) or len(entry) < 3:
                continue
            method, _parameter, target_id = entry[:3]
            if method == "EVO_NONE":
                continue
            if isinstance(target_id, str) and target_id.startswith("SPECIES_"):
                neighbors[species_id].add(target_id)
                neighbors[target_id].add(species_id)

    qualifying_ids = set()
    visited = set()
    for origin_id in original_kanto_johto:
        if origin_id in visited:
            continue
        component = set()
        pending = [origin_id]
        while pending:
            current = pending.pop()
            if current in component:
                continue
            component.add(current)
            visited.add(current)
            pending.extend(neighbors.get(current, ()))
        qualifying_ids.update(component)

    # Match the user-supplied appearance order to species names.
    name_to_id = {}
    for species_id, entry in species.items():
        name = entry.get("textData", {}).get("name", "")
        if isinstance(name, str) and name.strip():
            name_to_id[normalize_pokemon_name(name)] = species_id

    aliases = {
        "cynaquil": "cyndaquil",
        "cydaquil": "cyndaquil",
        "umbrean": "umbreon",
        "dundunsparce": "dudunsparce",
        "flaffy": "flaaffy",
    }

    ordered_ids = []
    for supplied_name in appearance_order_names:
        supplied_name = supplied_name.strip()
        if not supplied_name:
            continue
        lookup_name = aliases.get(
            normalize_pokemon_name(supplied_name),
            normalize_pokemon_name(supplied_name)
        )
        species_id = name_to_id.get(lookup_name)
        if species_id in qualifying_ids and species_id not in ordered_ids:
            ordered_ids.append(species_id)

    # Append other qualifying family members in National Dex order.
    ordered_ids.extend(
        species_id for species_id in national_dex_order
        if species_id in qualifying_ids and species_id in species
        and species_id not in ordered_ids
    )

    # Include any qualifying species absent from the National Dex sort table.
    remaining_ids = qualifying_ids.intersection(species) - set(ordered_ids)
    ordered_ids.extend(sorted(
        remaining_ids,
        key=lambda species_id: species[species_id].get("textData", {}).get("name", species_id).casefold()
    ))

    return ordered_ids

# ==========================================================
# MACHINE MOVE PROCESSING
# ==========================================================

def load_machine_moves(path):

    machine_moves = {}
    errors = []

    if not path.exists():
        raise FileNotFoundError(
            f"MachineMoves.c not found: {path}"
        )

    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):

            match = re.match(
                r"^\s*(MOVE_[A-Z0-9_]+)\s*,\s*//\s*TM(\d+)",
                line
            )

            if not match:
                continue

            move_id = match.group(1)
            tm_number = int(match.group(2))

            if move_id in machine_moves:
                errors.append(
                    f"Duplicate machine move: {move_id}"
                )
                continue

            machine_moves[move_id] = f"TM{tm_number:03d}"

    print(f"Machine moves loaded: {len(machine_moves)}")

    if errors:
        for error in errors:
            print(f"WARNING: {error}")

    return machine_moves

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
    moves,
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

def generate_html_viewer(
    species,
    normalized,
    evolutions,
    moves,
    type_icons,
    category_icons,
    machine_moves,
    viewer_dex_order,
    encounters,
    abilities
):
    pokemon_sprites = load_pokemon_sprites(species)
    print("\nGenerating HTML viewer...")

    output_path = OUTPUT_DIR / "learnset_viewer.html"

    # Combine species and learnset data into one embedded dataset.
    viewer_data = {
        "species": species,
        "learnsets": normalized,
        "evolutions": evolutions,
        "moves": moves,
        "typeIcons": type_icons,
        "categoryIcons": category_icons,
        "machineMoves": machine_moves,
        "viewerDexOrder": viewer_dex_order,
        "abilities": abilities,
        "pokemonSprites": pokemon_sprites,
        "encounters": encounters,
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

/* Full-width Pokémon information layout */
.pokemon-profile-layout {
    display: flex;
    flex-direction: row;
    gap: 24px;
    align-items: stretch;
    margin-bottom: 25px;
}

.profile-header {
    margin-bottom: 18px;
    min-width: 0;
}

/* Tighten spacing in the Pokémon profile header */
.profile-header h2 {
    margin-bottom: 6px;
}

.profile-header .types {
    margin: 0 0 6px 0;
}

.profile-header .classification {
    margin: 0 0 6px 0;
}

.profile-header .description {
    margin: 0;
    max-width: none;
    line-height: 1.6;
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

/* Main Pokémon viewer tabs */
.tab-bar {
    display: flex;
    gap: 8px;
    margin: 0 0 20px;
    padding-bottom: 10px;
    border-bottom: 1px solid var(--border);
}

.tab-button {
    padding: 11px 20px;
    border: 1px solid transparent;
    border-radius: 8px;
    background: transparent;
    color: var(--muted);
    font-size: 14px;
    font-weight: bold;
    cursor: pointer;
}

.tab-button:hover {
    background: var(--panel-light);
    color: var(--text);
}

.tab-button.active {
    background: var(--accent-soft);
    border-color: var(--border);
    color: var(--accent);
}

.tab-panel[hidden] {
    display: none !important;
}

.panel h3 {
    margin: 0 0 18px;
    font-size: 17px;
}

.stats-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 14px;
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
    grid-template-columns: repeat(6, minmax(0, 1fr));
    gap: 22px 28px;
    align-items: start;
}


.detail-label {
    color: var(--muted);
    font-size: 12px;
}

.detail-value {
    margin-top: 6px;
    font-size: 14px;
}

.pokedex-entry-detail {
    grid-column: 1 / -1;
}

.pokedex-entry-detail .detail-value {
    line-height: 1.6;
    white-space: pre-line;
}

.ability-entry {
    margin-top: 10px;
}

.ability-entry:first-child {
    margin-top: 6px;
}

.ability-entry strong {
    display: block;
    color: var(--text);
    font-size: 14px;
}

.ability-entry p {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 12px;
    line-height: 1.5;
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
.move-table-wrap {
    width: 100%;
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
}

.move-table {
    width: 100%;
    min-width: 540px;
    border-collapse: collapse;
    font-size: 13px;
}
.move-table th, .move-table td {
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    white-space: nowrap;
}
.move-table th {
    color: var(--muted);
    background: var(--panel-light);
    font-size: 11px;
    font-weight: normal;
    text-transform: uppercase;
    letter-spacing: .04em;
}

.move-category {
    text-align: center !important;
    vertical-align: middle;
}

.move-category-icon {
    display: block;
    width: 100px;
    height: 22px;
    object-fit: contain;
    object-position: center;
    margin: 0 auto;
}

.move-table .category-column {
    width: 125px;
    text-align: center;
}

/* Center the Type column heading and its contents in every table */
.move-table th.type-column,
.move-table td.move-type-cell {
    text-align: center;
    vertical-align: middle;
}

/* Keep type graphics centered and consistently sized */
.move-type-icon {
    display: block;
    width: 100px;
    height: 22px;
    object-fit: contain;
    object-position: center;
    margin: 0 auto;
}
.move-table tr:last-child td { border-bottom: none; }
.move-table td:first-child { font-weight: 600; }
.move-level {
    width: 76px;
    color: var(--accent);
    font-weight: bold;
}
.move-type {
    display: inline-flex;
    align-items: center;
    gap: 7px;
}
.move-type-icon {
    display: block;
    width: 100px;
    height: 22px;
    object-fit: contain;
    object-position: center;
    margin: 0 auto;
}
.move-type-fallback {
    display: inline-block;
    width: 100px;
    height: 22px;
}
.move-stat {
    color: var(--muted);
    font-variant-numeric: tabular-nums;
}
.learnset-empty {
    padding: 12px 0;
    color: var(--muted);
    font-size: 13px;
}
.move-data-note {
    margin: -6px 0 14px;
    color: var(--muted);
    font-size: 11px;
}

/* Two-column learnset layout */
.learnset-layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 24px;
    align-items: start;
}

/* Left and right learnset columns */
.learnset-column {
    display: flex;
    flex-direction: column;
    gap: 24px;
    min-width: 0;
}

/* Allow tables to scroll horizontally if needed */
.move-table-wrap {
    overflow-x: auto;
    width: 100%;
}

/* Stack columns on smaller screens */
@media (max-width: 900px) {
    .learnset-layout {
        grid-template-columns: 1fr;
    }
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
/* Consistent column widths across all learnset tables */
.move-table {
    width: 100%;
    table-layout: fixed;
}

/* Level column */
.move-table .level-column {
    width: 75px;
}

/* Move column in Level-up Moves */
.move-table .move-column {
    width: auto;
}

/* Move column in Egg and Tutor Moves */
.move-table .move-column-offset {
    padding-left: 75px;
}

/* Type column */
.move-table .type-column {
    width: 125px;
    text-align: center;
}

/* Power and Accuracy */
.move-table th:nth-last-child(2),
.move-table td:nth-last-child(2),
.move-table th:last-child,
.move-table td:last-child {
    width: 85px;
}

/* Compact evolution grid */
.evolution-layout {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 20px;
}

.evolution-column {
    min-width: 0;
}

.evolution-group {
    margin-top: 18px;
}

.evolution-group:first-child {
    margin-top: 0;
}

.evolution-group h4 {
    margin: 0 0 12px;
    color: var(--muted);
    font-size: 12px;
    text-transform: uppercase;
    letter-spacing: .05em;
}

.evolution-list {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 10px;
}

.evolution-entry {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    min-width: 0;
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

.evolution-link:hover {
    text-decoration: underline;
}

.evolution-requirement {
    color: var(--muted);
    font-size: 12px;
    text-align: right;
}

@media (max-width: 520px) {
    .evolution-entry {
        align-items: flex-start;
        flex-direction: column;
    }

    .evolution-requirement {
        text-align: left;
    }
}

/* Stack on smaller screens */
@media (max-width: 900px) {
    .evolution-layout {
        grid-template-columns: 1fr;
    }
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

.pokemon-type-icons {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 6px;
}

.pokemon-type-icon {
    width: 100px;
    height: 22px;
    object-fit: contain;
    display: block;
}
.pokemon-information {
    flex: 3;
    width: auto;
    min-width: 0;
    margin-top: 0;
}

.pokemon-info-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 24px 28px;
    align-items: start;
}

.info-cell {
    min-width: 0;
}

.info-cell .detail-label {
    margin-bottom: 7px;
    font-weight: 700;
    color: var(--text);
}

.info-cell .detail-value {
    color: var(--muted);
    font-size: 14px;
    line-height: 1.5;
}

.info-cell .ability-entry {
    margin-top: 0;
}

.info-cell .ability-entry strong {
    color: var(--text);
    font-size: 14px;
}

.info-cell .ability-entry p {
    margin: 4px 0 0;
    color: var(--muted);
    font-size: 12px;
    line-height: 1.5;
}

.ev-yield-list {
    display: flex;
    flex-direction: column;
    gap: 3px;
}

@media (max-width: 650px) {
    .pokemon-info-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
}

@media (max-width: 450px) {
    .pokemon-info-grid {
        grid-template-columns: 1fr;
    }
}

.info-pokedex {
    grid-column: span 3;
    min-width: 0;
}

.info-ability {
    grid-column: span 3;
    min-width: 0;
}

.ability-entry {
    min-width: 0;
}

.info-detail {
    grid-column: span 2;
    min-width: 0;
}

.info-pokedex .detail-value {
    white-space: pre-line;
}

.info-pokedex .detail-label {
    margin-bottom: 8px;
}

@media (max-width: 650px) {
    .details-grid {
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }

    .info-pokedex,
    .ability-list {
        grid-column: span 2;
    }

    .info-detail {
        grid-column: span 1;
    }
}

@media (max-width: 450px) {
    .details-grid {
        grid-template-columns: 1fr;
    }

    .info-pokedex,
    .ability-list,
    .info-detail {
        grid-column: span 1;
    }
}

.pokemon-profile-types {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 10px;
}

.pokemon-base-stats {
    flex: 1;
    width: auto;
    min-width: 0;
    margin-top: 0;
}

.profile-header {
    display: flex;
    justify-content: flex-start;
    align-items: center;
    gap: 25px;
    margin-bottom: 25px;
}

.profile-header-main {
    flex: 0 1 auto;
    min-width: 0;
}
.profile-evolution {
    flex: 0 0 50%;
    min-width: 0;
    display: flex;
    align-items: center;
    background: transparent;
    border: none;
    padding: 0;
    margin: 0;
}

.profile-evolution .evolution-layout {
    width: 100%;
}

.profile-evolution .evolution-column h4 {
    margin-top: 0;
}

@media (max-width: 900px) {
    .profile-header {
        flex-direction: column;
    }

    .profile-evolution {
        flex: 1;
        width: 100%;
    }
}
.ability-list {
    grid-column: span 3;
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
    min-width: 0;
}

.ability-entry {
    min-width: 0;
    margin-top: 0;
}

.training-growth {
    margin-top: 24px;
    padding-top: 18px;
    border-top: 1px solid var(--border-color, #ddd);
}

.training-growth h4 {
    margin: 0 0 14px;
}

.training-growth-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 20px 28px;
    align-items: start;
}

.ev-yield-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 12px;
}

.ev-yield {
    white-space: nowrap;
}

@media (max-width: 450px) {
    .training-growth-grid {
        grid-template-columns: 1fr;
    }
}
.pokemon-sprite-container {
    flex-shrink: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 2px;
}

.pokemon-sprite-gender {
    color: var(--muted);
    font-size: 12px;
    line-height: 1.2;
    text-align: center;
}

.pokemon-sprite-window {
    width: 80px;
    height: 80px;
    overflow: hidden;
    position: relative;
}

.pokemon-sprite-window img {
    width: 160px;
    height: 80px;
    max-width: none;
    display: block;
}
/* Encounter locations */

.encounter-location {
    padding: 14px 0;
    border-bottom: 1px solid var(--border);
}

.encounter-location:last-child {
    border-bottom: none;
    padding-bottom: 0;
}

.encounter-location h4 {
    margin: 0 0 12px;
    font-size: 14px;
    font-weight: 600;
    color: var(--text);
}

.encounter-methods {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
}

.encounter-entry {
    display: inline-flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 5px;
    padding: 6px 11px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 20px;
    min-width: 0;
}

.encounter-method {
    font-size: 12px;
    font-weight: 600;
    color: var(--text);
}

.encounter-method span {
    font-weight: 400;
    color: var(--muted);
}

.encounter-levels {
    font-size: 11px;
    color: var(--muted);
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
const encounters = data.encounters || {};
const moves = data.moves || {};
const machineMoves = data.machineMoves || {};
const typeIcons = data.typeIcons || {};
const pokemonSprites = data.pokemonSprites || {};
const categoryIcons = data.categoryIcons || {};
const abilities = data.abilities || {};

const pokemon = Object.values(species).sort((a, b) =>
    (a.textData.name || a.id).localeCompare(
        b.textData.name || b.id
    )
);

const viewerDexOrder = data.viewerDexOrder || [];

const searchInput = document.getElementById("search");
const pokemonList = document.getElementById("pokemon-list");
const profile = document.getElementById("profile");

let selectedId = null;
let activeTab = "info";

function setActiveTab(tab) {
    activeTab = tab;

    document.querySelectorAll(".tab-button").forEach(button => {
        const isActive = button.dataset.tab === tab;

        button.classList.toggle("active", isActive);
        button.setAttribute("aria-selected", String(isActive));
    });

    document.querySelectorAll(".tab-panel").forEach(panel => {
        panel.hidden = panel.id !== `tab-${tab}`;
    });
}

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
        .replace(/^(TYPE_|ABILITY_|EGG_GROUP_|GROWTH_)/, "")
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/\b\w/g, char => char.toUpperCase());
}

function renderAbilities(abilityIds) {
    const uniqueAbilities = [...new Set(abilityIds)]
        .filter(id => id && id !== "ABILITY_NONE");

    return uniqueAbilities.map(id => {
        const ability = abilities[id];

        if (!ability) {
            return `
                <div class="ability-entry">
                    <strong>${escapeHTML(readable(id))}</strong>
                    <p>Description unavailable.</p>
                </div>
            `;
        }

        return `
            <div class="ability-entry">
                <strong>${escapeHTML(ability.name)}</strong>
                <p>${escapeHTML(ability.description)}</p>
            </div>
        `;
    });
}

function renderPokemonList(filter = "") {

    const query = filter.trim().toLowerCase();

    // Look up Pokémon by their species ID.
    const pokemonById = new Map(
        pokemon.map(entry => [entry.id, entry])
    );

    // Follow the supplied appearance order, then appended National Dex order.
    const orderedPokemon = viewerDexOrder
        .map(speciesId => pokemonById.get(speciesId))
        .filter(Boolean);

    // Apply the existing search.
    const results = orderedPokemon.filter(entry =>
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
    const move = moves[moveId];
    if (move?.name) return move.name;
    return String(moveId ?? "")
        .replace(/^MOVE_/, "")
        .replaceAll("_", " ")
        .toLowerCase()
        .replace(/\b\w/g, char => char.toUpperCase());
}

function renderMoveRow(moveId, level = null, tmNumber = null) {
    const move = moves[moveId] || {};
    const typeId = move.type || "";
    const typeIcon = typeIcons[move.type];

    const typeCell = typeIcon
        ? `<img
                class="move-type-icon"
                src="${typeIcon}"
                alt="${move.typeName}"
            >`
        : `<span class="move-type-fallback"></span>`;

    const categoryName = move.categoryName || "Unknown";
    const categoryIcon = categoryIcons[categoryName];

    const categoryCell = categoryIcon
        ? `
            <td class="move-category">
                <img
                    class="move-category-icon"
                    src="${categoryIcon}"
                    alt="${escapeHTML(categoryName)}"
                    title="${escapeHTML(categoryName)}"
                >
            </td>
        `
        : `
            <td class="move-category">
                ${escapeHTML(categoryName)}
            </td>
        `;

    const accuracyValue = Number(move.accuracy ?? 0);
    
    const power = escapeHTML(
        String(move.powerDisplay ?? (
            Number(move.power) > 0 ? move.power : "—"
        ))
    );

    const accuracy = accuracyValue > 0
        ? `${escapeHTML(accuracyValue)}%` : "—";

    const levelCell = level !== null
        ? `<td class="move-level">${escapeHTML(level)}</td>`
        : "";

    const tmCell = tmNumber !== null
        ? `<td class="move-level">${escapeHTML(tmNumber)}</td>`
        : "";

    return `<tr>
        ${levelCell}
        ${tmCell}
        <td class="${level === null && tmNumber === null ? "move-column-offset" : ""}">
            ${escapeHTML(readableMove(moveId))}
        </td>
        <td class="move-type-cell">${typeCell}</td>
        ${categoryCell}
        <td class="move-stat">${power}</td>
        <td class="move-stat">${accuracy}</td>
    </tr>`;
}

function renderLearnsets(speciesId) {
    const learnset = learnsets[speciesId] || {};
    
    const categories = [
        { key: "LevelMoves", title: "Level-up Moves" },
        { key: "MachineMoves", title: "TM Moves" },
        { key: "EggMoves", title: "Egg Moves" },
        { key: "TutorMoves", title: "Tutor Moves" }
    ];

    let totalMoves = 0;

    categories.forEach(category => {
        const entries = Array.isArray(learnset[category.key])
            ? learnset[category.key] : [];
        totalMoves += entries.length;
    });

    let leftTables = "";
    let rightTables = "";

    let html = "";

    categories.forEach(category => {
        let entries = Array.isArray(learnset[category.key])
            ? [...learnset[category.key]]
            : [];

        if (category.key === "MachineMoves") {
            entries = entries
            .filter(moveId =>
                Object.prototype.hasOwnProperty.call(machineMoves, moveId)
            )
            .sort((a, b) => {
                const tmA = Number(machineMoves[a].replace("TM", ""));
                const tmB = Number(machineMoves[b].replace("TM", ""));
                return tmA - tmB;
            });
        }
        
        const filtered = entries;

        let tableHTML = `
            <section class="learnset-category">
                <h4>${category.title}</h4>
        `;

        if (filtered.length === 0) {
            tableHTML += `<div class="learnset-empty">${
                entries.length === 0
                    ? "No moves listed in this category."
                    : "No moves available."
            }</div>`;
        } else {
            const hasLevels = category.key === "LevelMoves";
            const hasTMs = category.key === "MachineMoves";

            tableHTML += `
                <div class="move-table-wrap">
                    <table class="move-table">
                        <thead>
                            <tr>
                                ${hasLevels ? "<th class=\"level-column\">Level</th>" : ""}
                                ${hasTMs ? "<th class=\"level-column\">TM</th>" : ""}
                                <th class="${hasLevels || hasTMs ? "" : "move-column-offset"}">Move</th>
                                <th class="type-column">Type</th>
                                <th class="category-column">Category</th>
                                <th>Power</th>
                                <th>Accuracy</th>
                            </tr>
                        </thead>
                        <tbody>
            `;

            filtered.forEach(entry => {
            if (hasLevels) {
                tableHTML += renderMoveRow(entry.Move, entry.Level);
            } else if (hasTMs) {
                const tmNumber = machineMoves[entry];

                // Never display a machine move without an assigned TM.
                if (!tmNumber) return;

                tableHTML += renderMoveRow(entry, null, tmNumber);
            } else {
                tableHTML += renderMoveRow(entry);
            }
        });

            tableHTML += `
                        </tbody>
                    </table>
                </div>
            `;
        }

        tableHTML += `</section>`;

        // Place TM Moves on the right.
        if (category.key === "MachineMoves") {
            rightTables += tableHTML;
        } else {
            leftTables += tableHTML;
        }
    });

    html += `
        <div class="learnset-layout">
            <div class="learnset-column">
                ${leftTables}
            </div>

            <div class="learnset-column">
                ${rightTables}
            </div>
        </div>
    `;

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
            ? evolution[section.key]
            : [];

        if (entries.length === 0) return;

        html += `
            <div class="evolution-group">
                <h4>${section.title}</h4>
                <div class="evolution-list">
        `;

        entries.forEach(entry => {
            const target = species[entry.species];
            const targetName = target?.textData?.name || entry.species;

            html += `
                <div class="evolution-entry">
                    <button
                        class="evolution-link"
                        type="button"
                        data-species-id="${escapeHTML(entry.species)}"
                    >
                        ${escapeHTML(targetName)}
                    </button>

                    <span class="evolution-requirement">
                        ${escapeHTML(entry.requirement || "Unknown requirement")}
                    </span>
                </div>
            `;
        });

        html += `
                </div>
            </div>
        `;
    });

    return html;
}

function renderEncounters(speciesId) {
    const entries = encounters[speciesId] || [];

    if (entries.length === 0) {
        return "";
    }

    // Group encounters by location.
    const locations = {};

    for (const entry of entries) {

        if (!locations[entry.location]) {
            locations[entry.location] = [];
        }

        locations[entry.location].push(entry);
    }

    let html = "";

    for (const [location, locationEntries] of Object.entries(locations)) {

        // Group duplicate slots by encounter method and time.
        const groups = {};

        for (const entry of locationEntries) {

            const key = `${entry.method}|${entry.time || ""}`;

            if (!groups[key]) {
                groups[key] = [];
            }

            groups[key].push(entry);
        }

        html += `
            <div class="encounter-location">
                <h4>${escapeHTML(location)}</h4>
                <div class="encounter-methods">
        `;

        for (const groupEntries of Object.values(groups)) {

            const first = groupEntries[0];

            const levels = groupEntries
                .filter(entry => entry.minLevel !== null)
                .map(entry => ({
                    min: entry.minLevel,
                    max: entry.maxLevel
                }));

            const levelText = levels.length
                ? [...new Set(levels.map(level =>
                    level.min === level.max
                        ? `${level.min}`
                        : `${level.min}-${level.max}`
                ))].join(", ")
                : "";

            html += `
                <div class="encounter-entry">
                    <div class="encounter-method">
                        ${escapeHTML(first.method)}
                        ${first.time ? ` <span>(${escapeHTML(first.time)})</span>` : ""}
                    </div>

                    ${levelText ? `
                        <div class="encounter-levels">
                            Levels: ${escapeHTML(levelText)}
                        </div>
                    ` : ""}
                </div>
            `;
        }

        html += `
                </div>
            </div>
        `;
    }

    return html;
}

function selectPokemon(speciesId) {

    const entry = species[speciesId];

    if (!entry) return;

    selectedId = speciesId;

    renderPokemonList(searchInput.value);

    const text = entry.textData || {};
    const details = entry.speciesData || {};

    const name = text.name || speciesId;
    const classification = text.classification || "";

    const types = details.types || [];
    const abilities = details.abilities || [];
    const eggGroups = details.eggGroups || [];

    const pokedexEntry = displayText(text.pokedexEntry || "").trim();

    const hatchCycles = details.hatchCycles ?? "Unknown";

    const baseFriendship = details.baseFriendship ?? "Unknown";

    const catchRate = details.catchRate ?? "Unknown";
    const expRate = details.expRate
        ? readable(details.expRate)
        : "Unknown";

    const evYields = details.evYields || {};

    const evYieldEntries = [
        ["HP", evYields.hp],
        ["Attack", evYields.attack],
        ["Defense", evYields.defense],
        ["Special Attack", evYields.spAttack],
        ["Special Defense", evYields.spDefense],
        ["Speed", evYields.speed]
    ].filter(([stat, value]) => Number(value) > 0);

    const evYieldHTML = evYieldEntries.length
        ? evYieldEntries.map(([stat, value]) =>
            `<span class="ev-yield">${stat}: +${value}</span>`
        ).join("")
        : "";

    const uniqueTypes = [...new Set(types)];

    const typeIconHTML = uniqueTypes.map(typeId => {
        const typeName = readable(typeId);
        const icon = typeIcons[typeId];

        if (!icon) {
            return `<span class="type">${escapeHTML(typeName)}</span>`;
        }

        return `
            <img
                class="pokemon-type-icon"
                src="${icon}"
                alt="${escapeHTML(typeName)}"
                title="${escapeHTML(typeName)}"
            >
        `;
    }).join("");

    const spriteData = pokemonSprites[speciesId] || {};
    const genderRatio = Number(details.genderRatio);

    // In Species.c, 0 means male-only, 254 means female-only,
    // and 255 means genderless. Other values are the female threshold
    // out of 256 possible values.
    let malePercentage = null;
    let femalePercentage = null;

    if (Number.isInteger(genderRatio) && genderRatio >= 0 && genderRatio <= 255) {
        if (genderRatio === 0) {
            malePercentage = 100;
            femalePercentage = 0;
        } else if (genderRatio === 254) {
            malePercentage = 0;
            femalePercentage = 100;
        } else if (genderRatio !== 255) {
            femalePercentage = Math.round((genderRatio / 256) * 100);
            malePercentage = 100 - femalePercentage;
        }
    }

    const genderDisplay = {
        male: { icon: "♂", percentage: malePercentage, label: "Male" },
        female: { icon: "♀", percentage: femalePercentage, label: "Female" },
    };

    const spriteHTML = ["male", "female"]
        .filter(gender => spriteData[gender])
        .map(gender => {
            const genderInfo = genderDisplay[gender];
            const percentageText = genderInfo.percentage === null
                ? ""
                : ` ${genderInfo.percentage}%`;

            return `
                <div class="pokemon-sprite-container">
                    <div class="pokemon-sprite-window">
                        <img
                            src="${spriteData[gender]}"
                            alt="${escapeHTML(name)} ${gender} sprite"
                            title="${genderInfo.label}"
                        >
                    </div>
                    <span class="pokemon-sprite-gender" aria-label="${genderInfo.label}${percentageText}">
                        ${genderInfo.icon}${percentageText}
                    </span>
                </div>
            `;
        })
        .join("");

    const abilityHTML = renderAbilities(abilities);

    const eggGroupText = [...new Set(eggGroups)]
        .map(readable)
        .join(", ") || "None listed";

    const statsHTML = renderStats(
        details.baseStats || {},
        entry.baseStatTotal
    );

    const evolutionHTML = renderEvolutions(speciesId);
    const encounterHTML = renderEncounters(speciesId);

    profile.innerHTML = `
    <section class="profile-header">
        <div class="profile-header-main">
            <h2>${escapeHTML(name)}</h2>
            <div class="classification">${escapeHTML(classification)}</div>
            <div class="pokemon-profile-types">
                ${typeIconHTML}
            </div>
        </div>
        ${spriteHTML}
    </section>

    <nav class="tab-bar" aria-label="Pokémon information tabs">
        <button
            type="button"
            class="tab-button"
            data-tab="info"
            aria-selected="true"
        >
            Pokémon Info
        </button>

        <button
            type="button"
            class="tab-button"
            data-tab="learnset"
            aria-selected="false"
        >
            Learnset
        </button>
    </nav>

    <!-- POKÉMON INFO TAB -->
    <section id="tab-info" class="tab-panel">

        <div class="pokemon-profile-layout">

            <section class="panel pokemon-information">
                <h3>Pokémon Information</h3>

                <div class="pokemon-info-grid">

                    <!-- Row 1 -->
                    <div class="info-cell">
                        <div class="detail-label">Pokédex Entry</div>
                        <div class="detail-value">
                            ${escapeHTML(pokedexEntry)}
                        </div>
                    </div>

                    <div class="info-cell">
                        ${abilityHTML.length > 0 ? `
                            <div class="detail-label">
                                ${abilityHTML.length === 1 ? "Ability" : "Ability 1"}
                            </div>
                            ${abilityHTML[0]}
                        ` : ""}
                    </div>

                    <div class="info-cell">
                        ${abilityHTML.length > 1 ? `
                            <div class="detail-label">Ability 2</div>
                            ${abilityHTML[1]}
                        ` : ""}
                    </div>

                    <!-- Row 2 -->
                    <div class="info-cell">
                        <div class="detail-label">Catch Rate</div>
                        <div class="detail-value">
                            ${escapeHTML(String(catchRate))}
                        </div>
                    </div>

                    <div class="info-cell">
                        <div class="detail-label">Base Friendship</div>
                        <div class="detail-value">
                            ${escapeHTML(String(baseFriendship))}
                        </div>
                    </div>

                    <div class="info-cell">
                        ${evYieldHTML ? `
                            <div class="detail-label">EV Yield</div>
                            <div class="detail-value ev-yield-list">
                                ${evYieldHTML}
                            </div>
                        ` : ""}
                    </div>

                    <!-- Row 3 -->
                    <div class="info-cell">
                        <div class="detail-label">Experience Rate</div>
                        <div class="detail-value">
                            ${escapeHTML(String(expRate))}
                        </div>
                    </div>

                    <div class="info-cell">
                        <div class="detail-label">Egg Groups</div>
                        <div class="detail-value">
                            ${escapeHTML(eggGroupText)}
                        </div>
                    </div>

                    <div class="info-cell">
                        <div class="detail-label">Hatch Cycles</div>
                        <div class="detail-value">
                            ${escapeHTML(String(hatchCycles))}
                        </div>
                    </div>

                </div>
            </section>

            <section class="panel pokemon-base-stats">
                <h3>Base Stats</h3>
                ${statsHTML}
            </section>

        </div>

        ${evolutionHTML ? `
            <section class="panel">
                <h3>Evolution</h3>
                ${evolutionHTML}
            </section>
        ` : ""}

        ${encounterHTML ? `
            <section class="panel">
                <h3>Encounters</h3>
                ${encounterHTML}
            </section>
        ` : ""}

    </section>

    <!-- LEARNSET TAB -->
    <section id="tab-learnset" class="tab-panel" hidden>
        <section class="panel">
            <h3>Learnset</h3>

            <div id="learnset-content">
                ${renderLearnsets(speciesId)}
            </div>
        </section>
    </section>

   
    `;

    setActiveTab(activeTab);
}

profile.addEventListener("click", event => {

    // Handle tab buttons.
    const tabButton = event.target.closest("[data-tab]");

    if (tabButton) {
        setActiveTab(tabButton.dataset.tab);
        return;
    }

    // Handle evolution links.
    const evolutionButton = event.target.closest("[data-species-id]");

    if (evolutionButton) {
        const targetId = evolutionButton.getAttribute("data-species-id");

        if (targetId && species[targetId]) {
            activeTab = "info";
            selectPokemon(targetId);
        }
    }
});

searchInput.addEventListener("input", () => {
    renderPokemonList(searchInput.value);
});

renderPokemonList();

// Select the first Pokémon when the viewer opens.
if (viewerDexOrder.length > 0) {
    selectPokemon(viewerDexOrder[0]);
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
    validation,
    move_errors=None,
    move_count=0
):

    print("\n========== LEARNSET VIEWER REPORT ==========")

    print(f"Species parsed: {len(species)}")
    print(f"Learnsets processed: {len(normalized)}")
    print(f"Unique moves in learnsets: {len(move_index)}")
    print(f"Move definitions parsed: {move_count}")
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
    print(f"Move parsing errors: {len(move_errors or [])}")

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

    if move_errors:
        print("\nMove parsing warnings:")
        for error in move_errors:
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
    national_dex_order = load_national_dex_order(INPUT_POKEDEX_SORT)
    appearance_order_names = load_appearance_order(INPUT_APPEARANCE_ORDER)
    moves, move_errors = load_moves()
    type_icons = load_type_icons(moves)
    category_icons = load_category_icons()
    encounters = parse_encounters(INPUT_ENCOUNTERS)
    machine_moves = load_machine_moves(INPUT_MACHINE_MOVES)

    abilities = json.loads(
        (SCRIPT_DIR / "abilities.json").read_text(encoding="utf-8")
    )

    raw_evolutions, evolution_parse_errors = load_evolutions()

    # Process species and build the viewer order from the appearance list and evolution families.
    species = process_species(raw_species)
    viewer_dex_order = build_viewer_dex_order(national_dex_order, species, raw_evolutions, appearance_order_names)
    
    print("Species loaded:", len(species))
    print("National Dex entries:", len(national_dex_order))
    print("Viewer Dex entries:", len(viewer_dex_order))
    print("First 10 viewer IDs:", viewer_dex_order[:10])

    # Process learnsets.
    (
        normalized,
        move_index,
        category_counts,
        learnset_errors
    ) = process_learnsets(raw_learnsets)

    evolutions, evolution_processing_errors = process_evolutions(raw_evolutions, moves)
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
        "moveDataCount": len(moves),
        "moveErrors": move_errors,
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
        moves,
        report
    )

    # Generate the standalone HTML viewer.
    generate_html_viewer(
        species,
        normalized,
        evolutions,
        moves,
        type_icons,
        category_icons,
        machine_moves,
        viewer_dex_order,
        encounters,
        abilities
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
        validation,
        move_errors,
        len(moves)
    )


if __name__ == "__main__":

    try:
        main()

    except Exception as error:

        print(f"\nERROR: {error}")

        import traceback
        traceback.print_exc()

    input("\nPress ENTER to exit...")
