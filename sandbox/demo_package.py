"""Versioned access to the synthetic reference demo package."""

from sandbox.demo_types import Account, Affiliation, DemoPackage, Department, Member, Membership

__all__ = [
    "Account",
    "Affiliation",
    "DemoPackage",
    "Department",
    "Member",
    "Membership",
    "reference_crest_png",
    "reference_package",
]


def reference_package(version: str) -> DemoPackage:
    from config.club.profiles.reference import PACKAGE

    if version != PACKAGE.version:
        raise ValueError("Unsupported demo package version")
    return PACKAGE


def reference_crest_png() -> bytes:
    from config.club.profiles.reference import CREST_PATH

    return CREST_PATH.read_bytes()
