import argparse
from collections import Counter
from copy import deepcopy
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree as ET


LOCALE_DIR = Path(__file__).resolve().parents[1] / 'src' / 'locale'
NAMESPACE = 'urn:oasis:names:tc:xliff:document:1.2'
XLIFF = f'{{{NAMESPACE}}}'
ET.register_namespace('', NAMESPACE)


def read_catalog(path):
    # Older catalogs can declare the UTF-8 encoding as utf8.
    tree = ET.ElementTree(ET.fromstring(path.read_text(encoding='utf-8')))
    units = tree.findall(f'.//{XLIFF}trans-unit')
    messages = {unit.get('id'): unit for unit in units}
    if not messages or any(not message_id for message_id in messages) or len(messages) != len(units):
        raise ValueError(f'{path}: expected a catalog with unique message IDs.')
    if any(unit.find(f'{XLIFF}source') is None for unit in units):
        raise ValueError(f'{path}: every message must have a source element.')
    return tree, messages


def message_content(message):
    # Keep the text and placeholder IDs. Angular can change equiv-text when reextracting.
    parts = [message.text or '']
    for placeholder in message:
        parts.extend((f'{{{placeholder.get("id")}}}', placeholder.tail or ''))
    return ' '.join(''.join(parts).split())


def reviewed_target(source, previous):
    if previous is None:
        return None
    previous_source = previous.find(f'{XLIFF}source')
    target = previous.find(f'{XLIFF}target')
    if previous_source is None or target is None or not message_content(target):
        return None
    if message_content(previous_source) != message_content(source):
        return None
    expected_ids = Counter(placeholder.get('id') for placeholder in source)
    translated_ids = Counter(placeholder.get('id') for placeholder in target)
    return target if expected_ids == translated_ids else None


def update_catalog(source_path, target_path, check):
    source_tree, source_messages = read_catalog(source_path)
    _, previous_messages = read_catalog(target_path)
    needs_translation = []
    for message_id, unit in source_messages.items():
        source = unit.find(f'{XLIFF}source')
        target = reviewed_target(source, previous_messages.get(message_id))
        if target is None:
            needs_translation.append(f'{message_id}: {message_content(source)}')

        if not check:
            translation = deepcopy(target) if target is not None else ET.Element(f'{XLIFF}target')
            translation.tail = unit[-1].tail
            unit[-1].tail = '\n        '
            unit.append(translation)

    if not check:
        source_tree.getroot().find(f'{XLIFF}file').set('target-language', 'it')
        with NamedTemporaryFile(dir=target_path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
        try:
            with temporary_path.open('wb') as file:
                source_tree.write(file, encoding='UTF-8', xml_declaration=True)
                file.write(b'\n')
            temporary_path.chmod(target_path.stat().st_mode & 0o777)
            temporary_path.replace(target_path)
        finally:
            temporary_path.unlink(missing_ok=True)

    if needs_translation:
        print('Italian translations to review:')
        for message in needs_translation:
            print(f'  {message}')
    else:
        print(f'All {len(source_messages)} active messages have Italian translations.')
    return int(check and bool(needs_translation))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Update or check the Italian XLIFF catalog.')
    parser.add_argument('--check', action='store_true', help='Check translations without writing the catalog.')
    parser.add_argument('--source', type=Path, default=LOCALE_DIR / 'messages.xlf', help='Angular source catalog.')
    arguments = parser.parse_args()
    try:
        raise SystemExit(update_catalog(arguments.source, LOCALE_DIR / 'messages.it.xlf', arguments.check))
    except (OSError, ValueError, ET.ParseError) as error:
        parser.exit(1, f'{error}\n')
