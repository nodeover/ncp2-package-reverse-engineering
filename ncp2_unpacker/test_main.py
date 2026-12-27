import contextlib
import io
import struct
import tempfile
import unittest
from pathlib import Path

import main


def command(name, data):
    return main.COMMAND_START + name + struct.pack('<I', len(data)) + data + main.COMMAND_END


def package(files, magic=b'NPQF'):
    """Build a package laid out as described in README.md."""
    table = data = b''
    for name, content in files:
        table += main.FILE_ENTRY.pack(name, len(data), 0, len(content), len(content), 0)
        data += content
    return (magic + bytes.fromhex('0100200403000300') + b'ARESNPQ_Test' + bytes(8)
            + command(b'INFO', struct.pack('<2I', 1, len(files)) + bytes(36))
            + command(b'FTBL', table) + command(b'DATA', data))


FILES = [(b'a.mp3', b'first'), (b'b.mp3', b''), (b'c.mp3', b'third')]


class ReadTest(unittest.TestCase):
    def names(self, *raw):
        return [file.name for file in main.read_package(package([(name, b'x') for name in raw]))]

    def test_files(self):
        expected = [('a.mp3', b'first'), ('b.mp3', b''), ('c.mp3', b'third')]
        for magic in (b'NPQF', b'RIFFNPQF'):
            self.assertEqual(main.read_package(package(FILES, magic)), expected)

    def test_names_stay_in_folder(self):
        self.assertEqual(self.names(b'../a.mp3', b'/tmp/b.mp3', b'..\\c.mp3', b'C:d.mp3', b'..', b''),
                         ['a.mp3', 'b.mp3', 'c.mp3', 'C_d.mp3', 'file_5', 'file_6'])

    def test_name_ends_at_first_zero(self):
        self.assertEqual(self.names(b'a.mp3\0junk'), ['a.mp3'])

    def test_name_encodings(self):
        self.assertEqual(self.names('가.mp3'.encode('cp949'), '나.mp3'.encode(), b'\xff.mp3'),
                         ['가.mp3', '나.mp3', 'file_3'])

    def test_duplicate_names(self):
        self.assertEqual(self.names(b'a.mp3', b'A.mp3', b'a.mp3', b'a_2.mp3'),
                         ['a.mp3', 'A_2.mp3', 'a_3.mp3', 'a_2_2.mp3'])

    def test_damaged(self):
        good = package(FILES)
        table = good.index(b'a.mp3')
        cases = {
            'empty': b'',
            'other file': b'ID3' + bytes(100),
            'header': good.replace(b'ARES', b'XXXX'),
            'unknown command': good.replace(b'INFO', b'XXXX'),
            'repeated command': good + command(b'DATA', b''),
            'no data': good[:good.index(b'DATA') - 8],
            'trailing bytes': good + b'junk',
            'table size': package([]).replace(command(b'FTBL', b''), command(b'FTBL', b'x')),
            'lengths differ': good[:table + 52] + struct.pack('<I', 1) + good[table + 56:],
            'out of range': good[:table + 44] + struct.pack('<I', 9999) + good[table + 48:],
        }
        for name, content in cases.items():
            with self.subTest(name), self.assertRaises(main.PackageError):
                main.read_package(content)

    def test_cut_off_anywhere(self):
        good = package(FILES)
        for length in range(len(good)):
            with self.subTest(length), self.assertRaises(main.PackageError):
                main.read_package(good[:length])


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.package = Path(folder.name) / 'book.ncp2'
        self.package.write_bytes(package(FILES))
        self.output = Path(folder.name) / 'book'

    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            main.main([str(self.package), *args])
        return output.getvalue()

    def test_extract(self):
        self.run_main()
        self.assertEqual({p.name: p.read_bytes() for p in self.output.iterdir()},
                         {'a.mp3': b'first', 'b.mp3': b'', 'c.mp3': b'third'})

    def test_list_writes_nothing(self):
        self.assertIn('c.mp3', self.run_main('--list'))
        self.assertFalse(self.output.exists())

    def test_existing_files_are_kept(self):
        self.output.mkdir()
        (self.output / 'c.mp3').write_bytes(b'mine')
        with self.assertRaises(SystemExit):
            self.run_main()
        self.assertEqual([p.name for p in self.output.iterdir()], ['c.mp3'])
        self.assertEqual((self.output / 'c.mp3').read_bytes(), b'mine')
        self.run_main('--force')
        self.assertEqual((self.output / 'c.mp3').read_bytes(), b'third')

    def test_missing_package(self):
        self.package.unlink()
        with self.assertRaisesRegex(SystemExit, 'error: '):
            self.run_main()


if __name__ == '__main__':
    unittest.main()
