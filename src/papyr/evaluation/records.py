"""Reading JSONL files whose lines must have exactly the fields a format names."""

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

JsonObject = Mapping[str, object]


@dataclass(frozen=True)
class Field:
    name: str
    kind: str  # "str", "int", "number", "bool", "list" or "object"
    choices: tuple[str, ...] = ()
    nullable: bool = False


@dataclass
class Problems:
    """Problems found while reading, each already prefixed with where it was found."""

    items: list[str] = field(default_factory=list)

    def add(self, where: str, message: str) -> None:
        self.items.append(f"{where}: {message}" if where else message)


def _is(kind: str, value: object) -> bool:
    match kind:
        case "str":
            return isinstance(value, str) and value != ""
        case "int":
            return isinstance(value, int) and not isinstance(value, bool)
        case "number":
            return isinstance(value, int | float) and not isinstance(value, bool)
        case "bool":
            return isinstance(value, bool)
        case "list":
            return isinstance(value, list)
        case _:
            return isinstance(value, dict)


_KIND_NAMES = {
    "str": "a non-empty string",
    "int": "an integer",
    "number": "a number",
    "bool": "true or false",
    "list": "a list",
    "object": "an object",
}


def check(
    record: JsonObject,
    fields: Sequence[Field],
    where: str,
    problems: Problems,
    *,
    ignored: frozenset[str] = frozenset(),
) -> bool:
    """Report missing, unknown and mistyped fields; True when the record has none.

    Fields in `ignored` aren't reported as unknown: the caller reports them its own way.
    """
    before = len(problems.items)
    names = [spec.name for spec in fields]
    for name in names:
        if name not in record:
            problems.add(where, f"missing field {name!r}")
    for name in record:
        if name not in names and name not in ignored:
            problems.add(where, f"unknown field {name!r}")
    for spec in fields:
        if spec.name not in record:
            continue
        value = record[spec.name]
        if value is None and spec.nullable:
            continue
        if spec.choices:
            if value not in spec.choices:
                problems.add(
                    where, f"{spec.name} must be one of {', '.join(spec.choices)}, not {value!r}"
                )
        elif not _is(spec.kind, value):
            problems.add(where, f"{spec.name} must be {_KIND_NAMES[spec.kind]}, not {value!r}")
    return len(problems.items) == before


def read_jsonl(path: Path, problems: Problems) -> Iterator[tuple[str, JsonObject]]:
    """Yield (where, object) for each line that holds a JSON object; report the others."""
    with path.open(encoding="utf-8") as file:
        for number, line in enumerate(file, 1):
            where = f"{path.name}:{number}"
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as error:
                problems.add(where, f"not valid JSON ({error.msg})")
                continue
            if not isinstance(value, dict):
                problems.add(where, "not a JSON object")
                continue
            yield where, value


def objects(value: object) -> list[JsonObject]:
    """The objects in a list field already checked to be a list; non-objects are dropped."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def text(record: JsonObject, name: str) -> str:
    value = record[name]
    return value if isinstance(value, str) else ""


def integer(record: JsonObject, name: str) -> int:
    value = record[name]
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def number(record: JsonObject, name: str) -> float:
    value = record[name]
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0.0
