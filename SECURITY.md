# Security

copuppet drives a browser as a signed-in user and treats every Copilot reply as untrusted text, so reports of a
weakness are welcome and taken seriously.

## Reporting a weakness

Report privately, never in a public issue or pull request, through a private security advisory on this repository:
https://github.com/Wombat164/copuppet/security/advisories/new

Include what you did, what you expected and what happened, with a minimal example. Never send real account names,
tenant details, documents or conversation content. We agree a disclosure timeline with you before anything is made
public, and credit you if you want it.

### Response targets

- We acknowledge a report within 5 working days.
- For a confirmed issue we give you a fix or a plan with dates within 30 days.

These are targets for a one-maintainer project without a support contract, not guarantees; if we need longer we say
so and why.

## Supported versions

| Version | Supported |
|---|---|
| main and the latest release | yes |
| older | no |

## In scope

- A Copilot reply, a document or a skin file that makes copuppet run code, write outside its folders or send data
  somewhere the user did not choose.
- Credentials, cookies or conversation content leaking into logs, files or error messages.
- The supply chain of this repository: workflows, pinned actions, hash-locked requirements and releases.

Out of scope: Microsoft Copilot or Microsoft Edge themselves; report those to Microsoft.
