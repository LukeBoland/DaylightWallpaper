#!/usr/bin/env python3
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import server


SETTINGS_FILE = server.SETTINGS_FILE
SELECTIONS = {
    "imageSources": ("Image sources", server.IMAGE_SOURCES),
    "newsLanguages": ("News languages", sorted(server.NEWS_LANGUAGES)),
    "newsTopics": ("News topics", sorted(server.NEWS_TOPICS)),
}
INTERACTIVE_FIELDS = {"settingsVersion", "refreshId", *SELECTIONS, "weather"}


def _prompt_new_settings(settings, original):
    for key, default in server.DEFAULT_SETTINGS.items():
        if key in INTERACTIVE_FIELDS:
            continue
        current = settings.get(key, default)
        if key in original and (default is None or type(current) is type(default)):
            continue
        expected_type = type(default).__name__
        while True:
            answer = input(
                f"\nNew setting '{key}' ({expected_type}) "
                f"[{json.dumps(default, ensure_ascii=False)}]: "
            ).strip()
            if not answer:
                settings[key] = default
                break
            try:
                value = json.loads(answer)
            except json.JSONDecodeError:
                print("Enter a JSON value, or press Enter to use the default.")
                continue
            if default is not None and type(value) is not type(default):
                print(f"Enter a value of type {expected_type}.")
                continue
            settings[key] = value
            break


def _prompt_selection(key, settings):
    label, choices = SELECTIONS[key]
    current = settings.get(key)
    if not isinstance(current, list):
        current = []
    current = [value for value in current if value in choices]
    if not current:
        current = server.DEFAULT_SETTINGS[key]

    print(f"\n{label}:")
    for index, value in enumerate(choices, start=1):
        print(f"  {index}. {value}")
    while True:
        answer = input(
            f"Choose comma-separated numbers or values "
            f"[{', '.join(current)}]: "
        ).strip()
        if not answer:
            settings[key] = current
            return
        selected = []
        try:
            for entry in answer.split(","):
                entry = entry.strip()
                choice = choices[int(entry) - 1] if entry.isdigit() else entry
                if choice not in choices:
                    raise ValueError
                if choice not in selected:
                    selected.append(choice)
        except (IndexError, ValueError):
            print("Choose one or more listed numbers or values.")
            continue
        settings[key] = selected
        return


def _prompt_weather(settings):
    weather = settings.get("weather")
    if not isinstance(weather, dict):
        weather = {}
    defaults = {**server.DEFAULT_SETTINGS["weather"], **weather}
    if not isinstance(defaults["enabled"], bool):
        defaults["enabled"] = server.DEFAULT_SETTINGS["weather"]["enabled"]
    if not isinstance(defaults["label"], str) or len(defaults["label"]) > 80:
        defaults["label"] = server.DEFAULT_SETTINGS["weather"]["label"]
    try:
        if defaults["latitude"] is not None:
            server.validate_coordinate(defaults["latitude"], -90, 90, "Latitude")
        if defaults["longitude"] is not None:
            server.validate_coordinate(defaults["longitude"], -180, 180, "Longitude")
    except ValueError:
        defaults["latitude"] = None
        defaults["longitude"] = None

    while True:
        answer = input(
            f"\nEnable local weather? [{'Y/n' if defaults['enabled'] else 'y/N'}]: "
        ).strip().lower()
        if not answer:
            enabled = defaults["enabled"]
            break
        if answer in {"y", "yes"}:
            enabled = True
            break
        if answer in {"n", "no"}:
            enabled = False
            break
        print("Enter yes or no.")

    label = input(f"Location name [{defaults['label']}]: ").strip()
    if not label:
        label = defaults["label"]

    while True:
        latitude_text = input(
            f"Latitude [{defaults.get('latitude') if defaults.get('latitude') is not None else ''}]: "
        ).strip()
        longitude_text = input(
            f"Longitude [{defaults.get('longitude') if defaults.get('longitude') is not None else ''}]: "
        ).strip()
        coordinates = []
        for text, key, coordinate_label in (
            (latitude_text, "latitude", "Latitude"),
            (longitude_text, "longitude", "Longitude"),
        ):
            if not text:
                coordinates.append(defaults.get(key))
            elif text.lower() in {"none", "null", "clear"}:
                coordinates.append(None)
            else:
                try:
                    coordinates.append(float(text))
                except ValueError:
                    print(f"{coordinate_label} must be a number or 'none'.")
                    break
        if len(coordinates) != 2:
            continue
        latitude, longitude = coordinates
        if not enabled and latitude is None and longitude is None:
            break
        try:
            server.validate_coordinate(latitude, -90, 90, "Latitude")
            server.validate_coordinate(longitude, -180, 180, "Longitude")
            break
        except ValueError as error:
            print(error)

    settings["weather"] = {
        "enabled": enabled,
        "latitude": latitude,
        "longitude": longitude,
        "label": label,
    }


def _interactive_setup(settings, original):
    if not sys.stdin.isatty():
        raise RuntimeError(
            "Settings need attention. Run setup_settings.py --import <backup> in a terminal."
        )
    print(
        "The saved settings cannot be used directly by this version. "
        "Imported values are shown as defaults; press Enter to keep them."
    )
    for key in SELECTIONS:
        _prompt_selection(key, settings)
    _prompt_weather(settings)
    _prompt_new_settings(settings, original if isinstance(original, dict) else {})


def _load_settings(source):
    if source is None:
        if not SETTINGS_FILE.exists():
            return dict(server.DEFAULT_SETTINGS)
        source = SETTINGS_FILE
    try:
        with Path(source).open(encoding="utf-8") as settings_file:
            return json.load(settings_file)
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(f"Could not import settings from {source}: {error}") from error


def prepare_settings(source):
    original = _load_settings(source)
    try:
        return server.migrate_settings(original)
    except (TypeError, ValueError) as migration_error:
        print(f"Settings migration needed: {migration_error}", file=sys.stderr)

    imported = dict(server.DEFAULT_SETTINGS)
    if isinstance(original, dict):
        imported.update(original)
        if "imageSources" not in original and "imageSource" in original:
            old_source = original["imageSource"]
            imported["imageSources"] = (
                list(server.IMAGE_SOURCES)
                if old_source == "rotate"
                else [old_source]
            )
        if isinstance(original.get("weather"), dict):
            imported["weather"] = {
                **server.DEFAULT_SETTINGS["weather"],
                **original["weather"],
            }
    imported["settingsVersion"] = server.SETTINGS_VERSION
    refresh_id = imported.get("refreshId")
    if isinstance(refresh_id, bool) or not isinstance(refresh_id, int) or refresh_id < 0:
        imported["refreshId"] = server.DEFAULT_SETTINGS["refreshId"]
    _interactive_setup(imported, original)
    imported["settingsVersion"] = server.SETTINGS_VERSION
    server.validate_settings(imported)
    return imported


def save_settings(settings):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(settings, ensure_ascii=False, indent=2) + "\n"
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=SETTINGS_FILE.parent, delete=False
        ) as temporary:
            temporary.write(payload)
            temporary_path = temporary.name
        os.replace(temporary_path, SETTINGS_FILE)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def main():
    parser = argparse.ArgumentParser(
        description="Import, migrate, or interactively repair Daylight settings."
    )
    parser.add_argument(
        "--import",
        dest="import_path",
        type=Path,
        help="read old settings from this JSON backup instead of the current file",
    )
    parser.add_argument(
        "--defaults",
        action="store_true",
        help="write versioned default settings when no settings file exists",
    )
    arguments = parser.parse_args()

    try:
        if arguments.defaults and not SETTINGS_FILE.exists() and not arguments.import_path:
            settings = dict(server.DEFAULT_SETTINGS)
        else:
            settings = prepare_settings(arguments.import_path)
        save_settings(settings)
    except (EOFError, OSError, RuntimeError, TypeError, ValueError) as error:
        print(f"Could not prepare Daylight settings: {error}", file=sys.stderr)
        return 1
    print(f"Daylight settings version {server.SETTINGS_VERSION} is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
