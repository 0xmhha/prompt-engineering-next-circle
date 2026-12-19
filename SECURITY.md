# Security Policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository instead ("Security" tab, "Report a vulnerability").

Include what you found, how to reproduce it, and what an attacker could do with
it. You should get a first response within 7 days.

## What counts as a security problem here

- A plugin, skill or tool that sends data somewhere the user did not expect.
- A skill output meant for sharing that still shows names or employee IDs.
- Prompt-injection paths in a skill that let input data change the agent's
  instructions.
- Committed credentials or personal data.

## Data handling

This repository processes HR-style data in its practice projects. The rules:

- Only synthetic data is committed.
- Data files are ignored by default (see `.gitignore`).
- Tools that read personal data run locally and do not call external services
  unless the README of that tool says so explicitly.
