"""Check startup safeguards without contacting a Docker daemon."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.test_environments import CheckError, Project


class LocalComposeTests(unittest.TestCase):
    def test_internal_bridge_requires_isolated_gateway_mode(self) -> None:
        project = Project("ci", {})
        network = {"name": f"{project.name}_private", "internal": True}
        with self.assertRaisesRegex(CheckError, "isolated"):
            project.verify_network(network)
        network["driver_opts"] = {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"}
        project.verify_network(network)

    def test_refuses_legacy_engine_before_publishing_ports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            cli = Path(directory) / "docker"
            cli.write_text('#!/bin/sh\n[ "$1" = version ] || exit 2\nprintf "27.5.1\\n"\n')
            cli.chmod(0o700)
            result = subprocess.run(
                ["bash", "tools/local_compose.sh", "up"],
                env={
                    "PATH": f"{directory}:{os.defpath}",
                    "HOME": directory,
                    "DOCKER_HOST": "unix:///unused.sock",
                },
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Docker Engine 28", result.stderr)
