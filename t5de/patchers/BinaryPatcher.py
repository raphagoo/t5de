import binascii
import inspect
import json
import os
import struct

from .Patcher import Patcher
from ..patches import binary as binary_patches

MANIFEST = 't5de-binary.json'


class BinaryPatcher(Patcher):
    """
    Patches the binary modules of the client.

    Unlike the other patchers this does not rewrite text. Every slot declares the
    bytes it expects at a fixed file offset and the bytes that replace them; the
    applied slots are recorded in t5de-binary.json so a patched client can be
    identified afterwards.
    """

    def __init__(self, cwd):
        super(BinaryPatcher, self).__init__(
            cwd,
            [cls() for name, cls in inspect.getmembers(binary_patches, inspect.isclass)]
        )
        self.__applied = []

    def setup(self):
        pass

    def patch(self, dry_run=False):
        for patch in self.patches:
            for slot in patch.slots:
                self.__patch_slot(slot, dry_run)

    def cleanup(self):
        if not self.__applied:
            return

        manifest = self.__read_manifest()

        for module, name, offset, path in self.__applied:
            slots = manifest['modules'].setdefault(module, {'slots': {}})
            image_base = self.__image_base(path)
            if image_base is not None:
                slots['preferred_base'] = image_base
            slots['slots'][name] = offset

        with open(self.__manifest_path(), 'w') as f:
            json.dump(manifest, f, indent=2, sort_keys=True)
            f.write('\n')

    def __patch_slot(self, slot, dry_run):
        name, module, offset, expected, value = slot
        path = os.path.join(self.cwd, 'IMVUClient', module)

        if not os.path.isfile(path):
            raise IOError('Could not find module: {}'.format(path))

        with open(path, 'rb') as f:
            contents = bytearray(f.read())

        found = bytes(contents[offset:offset + len(expected)])
        if found != expected:
            raise ValueError(
                '{}: {} expected {} at {:#x} but found {}'.format(
                    name, module, binascii.hexlify(expected), offset, binascii.hexlify(found)
                )
            )

        print('PATCHING: {} ({})'.format(module, name))

        if not dry_run:
            contents[offset:offset + len(value)] = value
            with open(path, 'wb') as f:
                f.write(bytes(contents))
            self.__applied.append((module, name, offset, path))

        print('PATCHED: {} ({})'.format(module, name))

    def __manifest_path(self):
        return os.path.join(self.cwd, 'IMVUClient', MANIFEST)

    def __read_manifest(self):
        path = self.__manifest_path()

        if os.path.isfile(path):
            try:
                with open(path, 'r') as f:
                    manifest = json.load(f)
            except ValueError:
                manifest = None

            if isinstance(manifest, dict) and isinstance(manifest.get('modules'), dict):
                manifest.setdefault('generated_by', 't5de BinaryPatcher')
                manifest.setdefault('version', 1)
                return manifest

        return {'generated_by': 't5de BinaryPatcher', 'version': 1, 'modules': {}}

    @staticmethod
    def __image_base(path):
        """
        Reads a PE32 module's preferred load address, which the manifest records
        alongside the patched slots.
        """
        with open(path, 'rb') as f:
            data = f.read(0x200)

        if len(data) < 0x40:
            return None

        pe_offset = struct.unpack_from('<I', data, 0x3c)[0]
        if data[pe_offset:pe_offset + 4] != b'PE\0\0':
            return None

        magic = struct.unpack_from('<H', data, pe_offset + 24)[0]
        if magic != 0x10b:
            return None

        return struct.unpack_from('<I', data, pe_offset + 0x34)[0]
