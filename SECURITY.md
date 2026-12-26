# Security policy

## Reporting

Please report vulnerabilities privately via GitHub → Security → "Report a
vulnerability" on this repository (or open a draft advisory). Do not open a
public issue for anything exploitable. We aim to answer within 3 days.

## Scope

- The static app (`app/src`, `app/public`) — XSS, injection into generated
  HTML, open redirects, dependency issues.
- The optional local bridge (`app/bridge`) — it binds `127.0.0.1` by default,
  refuses foreign browser origins, caps bodies at 2 MiB, validates the page
  reader (SSRF: literal IPs, DNS answers, redirect hops) and requires
  `confirm: true` for irreversible actions. Anything that bypasses those is
  in scope.
- Out of scope: anything requiring the user to paste their own API keys into
  the page (they never should), or issues in third-party sites.

## Design rules

- No secrets in the browser or the repo; bridge keys come from env only.
- The page reader and connectors never read credentials from a request.
- Every payment / trade / send call needs `confirm: true` on that call.
