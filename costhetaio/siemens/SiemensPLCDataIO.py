# Copyright (c) 2025 Uddipan Bagchi. All rights reserved.
# See LICENSE in the project root for license information.

"""
SiemensPLCDataIO: a PLCDataIO for the Siemens S7-1515 (Machine 2) through pyS7 (S7comm), used when
plc.vendor=siemens.

The IOServer uses symbolic tag names (the siemens.* keys of ApplicationConfiguration.properties); each name is
resolved to its absolute DB address through IOServerProperties.yaml. The S7 layer itself - address parsing, the tag
map with its clash checks, the pyS7 client with its connect retries and the bit-read fall-back - is
PyS7PLCBackend in plc_backend.py, which the command-line tools (test/s7_tag_check.py, test/s7_read_all_tags.py) use as well.

checkTagConfiguration() runs before the IOServer starts: every tag the IOServer uses must have an address in
IOServerProperties.yaml, and no two addresses may clash.
"""

from typing import Any, Dict, Iterable, Optional

from costhetaio.commonplc.PLCDataIO import PLCDataIO
from costhetaio.siemens.plc_backend import PyS7PLCBackend, load_tag_map, DEFAULT_PROPERTIES_PATH, parse_address

PROPERTIES_PATH: str = DEFAULT_PROPERTIES_PATH


class SiemensPLCDataIO(PLCDataIO):
    vendor = "Siemens"

    def __init__(self, ip: Optional[str] = None, name: str = "", propertiesPath: str = None):
        self.propertiesPath = propertiesPath or PROPERTIES_PATH
        self._backend = PyS7PLCBackend(ip=ip, properties_path=self.propertiesPath)
        super().__init__(ip=self._backend.ip, name=name)      # plc.address in the yaml wins over the given IP

    # ------------------------------------------------------------------------------------------ connection
    def _open(self) -> None:
        self._backend.open()

    def _close(self) -> None:
        self._backend.close()

    def _isConnected(self) -> bool:
        return self._backend.connected

    # ------------------------------------------------------------------------------------------ read / write
    def _read(self, tag: str) -> Any:
        return self._backend.read(tag).value

    def _write(self, tag: str, value: Any) -> None:
        self._backend.write(tag, value)

    def readPoints(self, points: Iterable[str]) -> Dict[str, Optional[bool]]:
        """CHANGES 483: alarm points given by address (DB600,X1.0; DB600.X1.0 taken too), all in one request
        (plc_backend.read_addresses). {point as given: bool}; a point that is not a bit address -> None; the whole read
        failing -> every point None."""
        points = list(points)
        out: Dict[str, Optional[bool]] = {p: None for p in points}
        good = {}
        for p in points:
            address = "".join(str(p or "").split()).upper()
            if address.startswith("DB") and "," not in address and ".X" in address:
                address = address.replace(".X", ",X", 1)
            try:
                if parse_address(address)[1] == "X":
                    good[p] = address
            except ValueError:
                pass
        if not good:
            return out
        try:
            values = self._backend.read_addresses(list(good.values()))
            for (p, _), v in zip(good.items(), values):
                out[p] = bool(v)
        except Exception:
            pass
        return out

    # ------------------------------------------------------------------------------------------ tag checks
    @classmethod
    def checkTagConfiguration(cls, tagNames: Dict[str, str], path: str = None) -> None:
        """Every tag the IOServer uses must have an address (load_tag_map also rejects clashing addresses)."""
        path = path or PROPERTIES_PATH
        _, tags = load_tag_map(path)
        missing = {a: n for a, n in tagNames.items() if n and n not in tags}
        if missing:
            raise ValueError(f"{path}: no address for {', '.join(f'{n} ({a})' for a, n in sorted(missing.items()))}")

    def addressFor(self, tag: str) -> Optional[str]:
        """The tag's DB address (IOServerProperties.yaml)."""
        return self._backend.address_for(tag)

    # ------------------------------------------------------------------------------------------ diagnostics
    def findPIDs(self) -> list:
        """Logix PID tags: not applicable on S7."""
        return []

    def printTagMap(self) -> None:
        """Print every tag of IOServerProperties.yaml with its address, type and direction."""
        _, tags = load_tag_map(self.propertiesPath)
        for name, (address, typ, direction) in tags.items():
            print(f"{name}: {address} {typ} {direction}")
