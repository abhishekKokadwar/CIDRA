# Security policy

## Report a vulnerability

Please report it privately: [open a private report](https://github.com/abhishekKokadwar/CIDRA/security/advisories/new)
(repository **Security** tab → **Report a vulnerability**). Do not open a public issue or pull request
for it, and leave real keys and tokens out of the report.

Include:

- the CIDRA commit or version, and how you run it (Action, CLI or server)
- the smallest repository, patch or input that shows the problem
- what an attacker gains

CIDRA has one maintainer, so there is no guaranteed response time. The report stays private while a fix
is prepared, and the published advisory credits you unless you ask otherwise.

## Supported versions

| Version | Security fixes |
|---|---|
| `main` | Yes |
| Latest [release](https://github.com/abhishekKokadwar/CIDRA/releases) | In the next release |
| Older releases and commits | No. Move your pin to a newer commit. |

## What counts

CIDRA runs code it does not trust, so these matter most:

- code in the sandbox reaching the host, the Docker socket, or the network during a test run
- a key or token reaching the sandbox, a log, a pull request comment or a saved run
- a patch that gets past the audit or the test comparison and is reported as **verified** when a required
  test did not pass
- a webhook, API or workflow input that runs commands, or writes files outside CIDRA's own folders
- a branch, comment or pull request written to GitHub when the settings did not allow it

These are known limits, not vulnerabilities:

- **A wrong fix that your tests do not catch is verified.** The verdict covers only what the tests check
  ([known gaps](docs/KNOWN_GAPS.md)).
- **Dependency installation has network access.** It runs in a separate throwaway container.
- **A Docker or kernel zero-day**, or a model provider that keeps the code you send it.

The [threat model](docs/threat/threat_model.md) lists the attackers, the controls and the full scope.
