"""List or extract the files in an NCP or NCP2 package. See README.md for the format."""
import argparse
import re
import struct
import sys
from pathlib import Path
from typing import NamedTuple

HEADER_STRING = b'ARESNPQ_Test'
COMMAND_START = b'PSa\x10d\x00\x00\x00'
COMMAND_END = b'\x00\x00PE'
COMMANDS = (b'INFO', b'FTBL', b'DATA')
FILE_ENTRY = struct.Struct('<44s5I')  # name, offset, zero, length, length again, zero


class PackageError(Exception):
    """The file is not a package this program can read."""


class PackedFile(NamedTuple):
    name: str  # safe to use as a file name, and unique in the package
    data: bytes


def read_commands(package):
    """Return the data block of each command in the package."""
    if package.startswith(b'NPQF'):
        position = 4
    elif package.startswith(b'RIFFNPQF'):
        position = 8
    else:
        raise PackageError('not an NCP or NCP2 package')

    # 8 unknown bytes that differ between packages, a fixed string, 8 zero bytes
    if package[position + 8:position + 28] != HEADER_STRING + bytes(8):
        raise PackageError('unexpected header')
    position += 28

    commands = {}
    while position < len(package):
        start = position + 16
        if package[position:position + 8] != COMMAND_START or start > len(package):
            raise PackageError(f'expected a command at byte {position}')
        name, length = struct.unpack_from('<4sI', package, position + 8)
        if name not in COMMANDS:
            raise PackageError(f'unknown command {name!r} at byte {position}')
        if name in commands:
            raise PackageError(f'more than one {name.decode()} command')
        end = start + length
        if package[end:end + 4] != COMMAND_END:
            raise PackageError(f'{name.decode()} command is damaged or cut off')
        commands[name] = package[start:end]
        position = end + 4
    return commands


def safe_name(raw, number):
    """Turn a stored name into a plain file name that cannot leave the output folder."""
    raw = raw.split(b'\x00', 1)[0]
    for encoding in ('utf-8', 'cp949'):
        try:
            name = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            pass
    else:
        name = ''
    name = re.split(r'[/\\]', name)[-1]
    name = re.sub(r'[\x00-\x1f\x7f<>:"|?*]', '_', name).rstrip('. ')
    return name or f'file_{number}'


def read_package(package):
    """Return the files in a package, given its contents as bytes."""
    commands = read_commands(package)
    for name in (b'FTBL', b'DATA'):
        if name not in commands:
            raise PackageError(f'no {name.decode()} command')
    table, data = commands[b'FTBL'], commands[b'DATA']
    if len(table) % FILE_ENTRY.size:
        raise PackageError('unexpected file table size')

    files = []
    used = set()
    for number, entry in enumerate(FILE_ENTRY.iter_unpack(table), 1):
        raw_name, offset, _, length, length_again, _ = entry
        name = safe_name(raw_name, number)
        if length != length_again:
            raise PackageError(f'the two lengths of {name} differ')
        if offset + length > len(data):
            raise PackageError(f'{name} is outside the data block')

        # Compare in lower case: many file systems ignore case.
        path, copy = Path(name), 2
        while name.lower() in used:
            name = f'{path.stem}_{copy}{path.suffix}'
            copy += 1
        used.add(name.lower())
        files.append(PackedFile(name, data[offset:offset + length]))
    return files


def extract(files, folder, overwrite=False):
    """Write the files to a folder, creating it if needed."""
    folder = Path(folder)
    if not overwrite:
        for file in files:
            if (folder / file.name).exists():
                raise FileExistsError(f'{folder / file.name} already exists; use -f to overwrite')
    folder.mkdir(parents=True, exist_ok=True)
    for file in files:
        (folder / file.name).write_bytes(file.data)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Extract the files in an NCP or NCP2 package.')
    parser.add_argument('package', type=Path, help='package file (.ncp or .ncp2)')
    parser.add_argument('-o', '--output', type=Path, metavar='FOLDER',
                        help='output folder (default: package name without its extension)')
    parser.add_argument('-l', '--list', action='store_true', help='only list the files')
    parser.add_argument('-f', '--force', action='store_true', help='overwrite existing files')
    args = parser.parse_args(argv)

    try:
        files = read_package(args.package.read_bytes())
        for file in files:
            print(f'{len(file.data):>10}  {file.name}')
        if args.list:
            print(f'{len(files)} files')
        else:
            folder = args.output or args.package.with_suffix('')
            extract(files, folder, args.force)
            print(f'{len(files)} files extracted to {folder}')
    except (PackageError, OSError) as error:
        sys.exit(f'error: {error}')


if __name__ == '__main__':
    main()
