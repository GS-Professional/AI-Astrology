"""Pinned computation inputs, asset digests, and conventions shared by setup and wrapper."""

# Release baseline pin — kept authoritative until a candidate passes full parity acceptance.
PYJHORA_REPOSITORY = "https://github.com/naturalstupid/PyJHora.git"
PYJHORA_COMMIT = "48e57d29b47a3143519910a24866758116467485"
PYJHORA_VERSION = "5.0"
SWISSEPH_PACKAGE = "2.10.3.2"

# Tracked upstream candidate (ported via per-version adapters in engine/compat_adapters.py;
# test in a separate venv before promoting PYJHORA_COMMIT).
CANDIDATE_PYJHORA_COMMIT = "a7929fd8a0649c2363de59d2c7b9cc549451d6fb"
CANDIDATE_PYJHORA_DIST_VERSION = "5.0.1"
CANDIDATE_PYJHORA_RUNTIME_VERSION = "5.0.2"

EPHEMERIS_FILES = {
    "sepl_18.se1": 484055,
    "semo_18.se1": 1304771,
    "seplm48.se1": 521081,
    "semom48.se1": 1398880,
}

EPHEMERIS_SHA256 = {
    "sepl_18.se1": "0b7e416e3c1be9e6a0dd1d711dae7f7685793a0e7df13f76363a493dc27b6ea1",
    "semo_18.se1": "ecfa54dbf5bc0b5a9bc3e04ed28629a821e98625eacae38f4070593bba0e2980",
    "seplm48.se1": "c8fc787a46f983b8ea85b2d9355bb10ac02248d102f7b75ae66eb3edef1f41b7",
    "semom48.se1": "9a2c41eb726ce25ef574cf93658592af770ab3ff1e75f98206165caac459d4be",
}

# Explicit default conventions (never left to mutable upstream library globals).
DEFAULT_AYANAMSA = "LAHIRI"
DEFAULT_NODES = "True"
DEFAULT_HOUSES = "whole-sign"
DEFAULT_DASHA_YEAR_MODE = "TRUE_SIDEREAL_YEAR"
DEFAULT_DASHA_YEAR_ENUM_VALUE = 2
DEFAULT_COMBUSTION_RULE = "bphs_ch7_v28_30"
DEFAULT_TITHI_END_METHOD = "drik_inverse_lagrange_phase_boundary"

# Bumped when wrapper calculation output or authoritative conventions change.
CALCULATION_VERSION = 5
LEGACY_CALCULATION_VERSIONS = (3, 4)
