"""Personal data stays out of what agents read and out of the code; agents read the organisation's knowledge."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "factory"))
sys.path.insert(0, str(ROOT / "factory" / "scripts"))
import factory as core  # noqa: E402
import flow  # noqa: E402
import pii  # noqa: E402
import security_scan  # noqa: E402


class DetectTest(unittest.TestCase):
    def test_finds_each_kind(self):
        text = ("Mail ramesh.k@rssb.org, call +91 98765 43210, switch 100.100.30.53 MAC 3C:52:82:1A:2B:3C, "
                "PAN ABCPE1234F, card 4539 1488 0343 6467")
        kinds = [k for k, _ in pii.find(text)]
        for kind in ("EMAIL", "PHONE", "IP", "MAC", "PAN", "CARD"):
            self.assertIn(kind, kinds)

    def test_leaves_safe_and_ordinary_values(self):
        text = "test@example.com at 192.0.2.10 and 127.0.0.1; totals 1500000, order 98765, card 4111 1111 1111 1111"
        self.assertEqual([], pii.find(text))

    def test_mac_addresses_in_every_common_form(self):
        for text in ("switch 3C:52:82:1A:2B:3C", "switch 3c-52-82-1a-2b-3c", "Gi1/0/1 3c52.821a.2b3c dynamic",
                     "MAC 3C52821A2B3C on port 4", "mac address: 3c52821a2b3c"):
            self.assertEqual(["MAC"], [k for k, _ in pii.find(text)], text)
        self.assertEqual("MAC [MAC-1] on port 4", pii.redact("MAC 3C52821A2B3C on port 4")[0])   # the value only

    def test_hashes_and_versions_are_not_macs_or_ips(self):
        for text in ("commit 3c52821a2b3c fixed it", "sha 3c52821a2b3c4d5e", "upgrade to 10.0.404", "file v1.2.3.4"):
            self.assertEqual([], pii.find(text), text)

    def test_aadhaar_needs_a_valid_checksum(self):
        self.assertEqual([], pii.find("reference 2345 6789 0123"))

    def test_redacts_with_numbered_placeholders_and_counts(self):
        text, counts = pii.redact("a@rssb.org then b@rssb.org then a@rssb.org again")
        self.assertEqual("[EMAIL-1] then [EMAIL-2] then [EMAIL-1] again", text)
        self.assertEqual({"EMAIL": 2}, counts)
        self.assertEqual("2 emails, 1 IP address", pii.describe({"EMAIL": 2, "IP": 1}))

    def test_an_allowed_value_is_kept(self):
        self.assertEqual([], pii.find("write to support@rssb.org", allow=[r"^support@rssb\.org$"]))


class RedactIntakeTest(unittest.TestCase):
    def test_the_issue_is_redacted_before_agents_and_it_is_said(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            (state / "items").mkdir()
            item = {"id": "GL9", "stage": "read-issue", "attempts": {}}
            with patch.object(flow, "STATE", state), patch.object(flow, "DEFINITION", {"stages": []}):
                flow.context_file(item).write_text("Rack locks. Contact ramesh.k@rssb.org, server 100.100.30.53.")
                flow.redact_context(item)
                text = flow.context_file(item).read_text()
            self.assertNotIn("ramesh", text)
            self.assertIn("[EMAIL-1]", text)
            self.assertEqual("1 email, 1 IP address", item["redacted"])
            event = json.loads((state / "events.jsonl").read_text().splitlines()[-1])
            self.assertEqual("personal data redacted", event["event"])
            self.assertIn("Personal data redacted", flow.describe(event))


class AgentSessionTest(unittest.TestCase):
    def run_agent(self, root):
        seen = {}

        def fake_run(cmd, **kwargs):
            seen.update(cmd=cmd, env=kwargs.get("env", {}))
            return SimpleNamespace(stdout=json.dumps({"result": "done", "total_cost_usd": 0.01}), stderr="", returncode=0)
        with patch.object(core, "TARGETS", root / "targets"), patch.object(core, "NAME", "shop"), \
                patch.object(core, "PRESUBMIT", ["presubmit"]), patch.object(core, "EXTRA_TOOLS", []), \
                patch.object(core.subprocess, "run", side_effect=fake_run):
            core.run_headless({"agent": "spec", "prompt": "p", "cwd": str(root)})
        return seen

    def test_secret_and_data_files_are_denied_by_permission_and_hook(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "targets" / "shop").mkdir(parents=True)
            seen = self.run_agent(root)
        settings = json.loads(seen["cmd"][seen["cmd"].index("--settings") + 1])
        self.assertIn("Read(**/.env)", settings["permissions"]["deny"])
        self.assertIn("read_guard.py", settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
        self.assertIn("**/.env", json.loads(seen["env"]["FACTORY_DENY_READ"]))
        self.assertNotIn("**/*.sql", core.DENY_READ)   # changesets stay readable; only dumps are denied

    def test_a_target_can_set_its_own_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "targets" / "shop").mkdir(parents=True)
            (root / "targets" / "shop" / "target.json").write_text(json.dumps({"deny_read": ["**/private/**"]}))
            seen = self.run_agent(root)
        self.assertEqual(["**/private/**"], json.loads(seen["env"]["FACTORY_DENY_READ"]))

    def test_the_organisation_knowledge_is_readable_when_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "targets" / "shop").mkdir(parents=True)
            self.assertNotIn(str(root / "knowledge"), self.run_agent(root)["cmd"])
            (root / "knowledge").mkdir()
            (root / "knowledge" / "INDEX.md").write_text("# Shared services\n")
            self.assertIn(str(root / "knowledge"), self.run_agent(root)["cmd"])


class ReadGuardTest(unittest.TestCase):
    def guard(self, command, patterns):
        return subprocess.run([sys.executable, str(ROOT / "factory" / "scripts" / "read_guard.py")],
                              input=json.dumps({"tool_input": {"command": command}}), text=True, capture_output=True,
                              env=dict(os.environ, FACTORY_DENY_READ=json.dumps(patterns))).returncode

    def test_blocks_a_command_naming_a_denied_file(self):
        self.assertEqual(2, self.guard("cat backend/.env", ["**/.env"]))
        self.assertEqual(2, self.guard("git show HEAD:config/appsettings.Production.json", ["**/appsettings.Production*.json"]))

    def test_lets_ordinary_commands_through(self):
        self.assertEqual(0, self.guard("dotnet build backend/InfraManagement.slnx", ["**/.env", "**/*.csv"]))

    def test_the_default_list_blocks_secrets_and_lets_work_through(self):
        # Regression: `**/secrets/**` once reduced to `**`, which matched every word and blocked every command,
        # and stripping "./" with lstrip turned `.env` into `env`, which let it through.
        for command in ("dotnet build backend/InfraManagement.slnx", "pnpm test", "git status", "ls secrets", "node --test"):
            self.assertEqual(0, self.guard(command, core.DENY_READ), command)
        for command in ("cat .env", "cat ./.env", "git show HEAD:backend/.env", "cat config/secrets/prod.json",
                        "python3 -c open('data/export.csv')"):
            self.assertEqual(2, self.guard(command, core.DENY_READ), command)


class ChangeScanTest(unittest.TestCase):
    def test_personal_data_in_added_lines_is_found_and_masked(self):
        with tempfile.TemporaryDirectory() as tmp:
            for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
                subprocess.run(["git"] + cmd, cwd=tmp, check=True)
            (Path(tmp) / "seed.cs").write_text("// owner: old@rssb.org\n")
            subprocess.run(["git", "add", "."], cwd=tmp, check=True)
            subprocess.run(["git", "commit", "-qm", "base"], cwd=tmp, check=True)
            (Path(tmp) / "seed.cs").write_text("// owner: old@rssb.org\nvar ip = \"100.100.30.53\";\n")
            subprocess.run(["git", "commit", "-qam", "change"], cwd=tmp, check=True)
            found = security_scan.personal_data(Path(tmp), "HEAD~1", [])
        self.assertEqual(1, len(found))                  # only what the change added
        self.assertIn("ip 10***53 in seed.cs", found[0])
        self.assertNotIn("100.100.30.53", found[0])


if __name__ == "__main__":
    unittest.main()


class SecretsAndDataTest(unittest.TestCase):
    """Secrets and pasted records are stopped before they reach a model, like personal data."""

    def test_secrets_in_known_formats_are_found_and_only_the_secret_is_replaced(self):
        cases = {
            "my token " + "glpat" + "-AbCdEf1234567890xyzQ": "my token [SECRET-1]",   # built here, so no scanner takes it for real
            "Server=db;User Id=app;Password=S3cret!x;": "Server=db;User Id=app;Password=[SECRET-1];",
            'password: "Tr0ub4dor&3"': 'password: "[SECRET-1]"',
            "the password is Bluesky2024": "the password is [SECRET-1]",
            "key AKIAIOSFODNN7EXAMPLF here": "key [SECRET-1] here",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\n-----END RSA PRIVATE KEY-----": "[SECRET-1]",
        }
        for text, redacted in cases.items():
            self.assertEqual(redacted, pii.redact(text)[0], text)
        self.assertEqual("1 secret (password, key or token)", pii.describe({"SECRET": 1}))

    def test_code_and_placeholders_are_not_secrets(self):
        for text in ("var p = request.Password;", 'password = "${DB_PASSWORD}"', "Password=<your-password>",
                     "token: string", "set apiKey = 'example-key-123'", 'options.Password = config["Db:Password"];',
                     "Password = settings.Db.Password", "add a password field to the form"):
            self.assertEqual([], pii.find(text), text)

    def test_a_database_url_gives_up_its_password_and_its_address(self):
        self.assertEqual("postgres://app:[SECRET-1]@[IP-1]:5432/x", pii.redact("postgres://app:Hunter22@10.1.2.3:5432/x")[0])

    def test_ip_addresses_with_a_port_and_compressed_ipv6(self):
        # Regression: an address followed by a port, and IPv6 written with ::, used to pass unseen.
        self.assertEqual(["IP"], [k for k, _ in pii.find("Server=10.20.30.40:1433")])
        self.assertEqual(["IP"], [k for k, _ in pii.find("gateway fe80::1:2:3:4 up")])
        for text in ("at 12:30:45", "std::vector", "doc 2001:db8::7", "loopback ::1"):
            self.assertEqual([], pii.find(text), text)

    def test_the_security_gate_leaves_secrets_to_gitleaks(self):
        self.assertEqual([], pii.find("Password=S3cret!x;", secrets=False))

    def test_pasted_table_and_sql_rows_are_counted(self):
        table = "id\tname\tcity\n" + "".join("{}\tName{}\tDelhi\n".format(i, i) for i in range(12))
        psql = " id | name | city\n----+------+-----\n" + "".join(" {} | N{} | Pune\n".format(i, i) for i in range(12))
        sql = "".join("INSERT INTO sewadar VALUES ({}, 'N{}', 'Pune');\n".format(i, i) for i in range(12))
        for text in (table, psql, sql):
            self.assertGreaterEqual(pii.data_rows(text), 12)
        code = "def total(a, b):\n    return add(a, b)\n\nprint(total(1, 2))\n" * 3
        self.assertLess(pii.data_rows(code), 10)


class FileContentGuardTest(unittest.TestCase):
    """Gap: an ordinary file holding a secret or real addresses used to be read and sent to the model."""

    def guard(self, data, cwd, allow=()):
        data = dict(data, cwd=str(cwd))
        return subprocess.run([sys.executable, str(ROOT / "factory" / "scripts" / "read_guard.py")],
                              input=json.dumps(data), text=True, capture_output=True,
                              env=dict(os.environ, FACTORY_DENY_READ=json.dumps(core.DENY_READ),
                                       FACTORY_PII_ALLOW=json.dumps(list(allow))))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "appsettings.Development.json").write_text('{"Db": "Server=db;Password=S3cret!x;"}')
        (self.dir / "seed.sql").write_text("-- switches\nUPDATE switch SET ip = '10.20.30.40';\n")
        (self.dir / "Program.cs").write_text("var app = builder.Build();\napp.Run();\n")
        (self.dir / "docs").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_reading_a_file_with_a_secret_or_an_address_is_refused(self):
        for name in ("appsettings.Development.json", "seed.sql"):
            proc = self.guard({"tool_name": "Read", "tool_input": {"file_path": str(self.dir / name)}}, self.dir)
            self.assertEqual(2, proc.returncode, name)
            self.assertIn(name, proc.stderr)
        self.assertIn("1 secret", self.guard({"tool_name": "Read", "tool_input": {"file_path": "appsettings.Development.json"}},
                                             self.dir).stderr)

    def test_shell_commands_that_print_such_a_file_are_refused(self):
        for command in ("cat seed.sql", "grep -n ip seed.sql | head", "head -5 appsettings.Development.json"):
            self.assertEqual(2, self.guard({"tool_name": "Bash", "tool_input": {"command": command}}, self.dir).returncode, command)
        self.assertEqual(2, self.guard({"tool_name": "Grep", "tool_input": {"pattern": "ip", "path": "seed.sql"}}, self.dir).returncode)

    def test_ordinary_files_and_commands_go_through(self):
        for data in ({"tool_name": "Read", "tool_input": {"file_path": str(self.dir / "Program.cs")}},
                     {"tool_name": "Bash", "tool_input": {"command": "cat Program.cs"}},
                     {"tool_name": "Bash", "tool_input": {"command": "dotnet build seed.sql"}},   # not a command that prints it
                     {"tool_name": "Grep", "tool_input": {"pattern": "Run", "path": "docs"}}):
            self.assertEqual(0, self.guard(data, self.dir).returncode, data)

    def test_values_the_pipeline_allows_pass(self):
        proc = self.guard({"tool_name": "Read", "tool_input": {"file_path": "seed.sql"}}, self.dir, allow=[r"^10\.20\.30\.40$"])
        self.assertEqual(0, proc.returncode)

    def test_agents_have_the_guard_on_reads(self):
        self.assertIn('"matcher": "Bash|Read|Grep"', (ROOT / "factory" / "factory.py").read_text())
