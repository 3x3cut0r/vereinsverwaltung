"""Versioned access to the synthetic reference demo package."""

from sandbox.demo_types import Account, Affiliation, DemoPackage, Department, Member, Membership

__all__ = [
    "Account",
    "Affiliation",
    "DemoPackage",
    "Department",
    "Member",
    "Membership",
    "reference_package",
]


def reference_package(version: str) -> DemoPackage:
    from config.club.profiles.reference import PACKAGE

    if version != PACKAGE.version:
        raise ValueError("Unsupported demo package version")
    return PACKAGE
