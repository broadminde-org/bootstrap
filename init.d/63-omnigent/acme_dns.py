#!/usr/bin/env python3
"""Report Omnigent's public DNS-01 delegation without exposing credentials."""

import argparse
import json
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.request

DOH_ENDPOINT = "https://cloudflare-dns.com/dns-query"
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")


def fqdn(value, field):
    if (not isinstance(value, str) or len(value) > 253 or value != value.lower()
            or len(value.split(".")) < 2
            or not all(LABEL.fullmatch(label) for label in value.split("."))):
        raise ValueError(f"invalid {field}")
    return value


def public_delegation(hostname, acme_config):
    with open(acme_config, encoding="utf-8") as handle:
        credentials = json.load(handle)
    target = fqdn(credentials.get("fulldomain"), "acme-dns fulldomain")
    challenge = f"_acme-challenge.{hostname}"
    print(f"Omnigent DNS-01 public CNAME: {challenge} CNAME {target}", flush=True)
    return challenge, target


def doh_answers(challenge):
    url = DOH_ENDPOINT + "?" + urllib.parse.urlencode({"name": challenge, "type": "CNAME"})
    request = urllib.request.Request(url, headers={"Accept": "application/dns-json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        if response.status != 200:
            raise OSError("public DNS resolver returned an HTTP error")
        payload = json.load(response)
    if not isinstance(payload, dict) or type(payload.get("Status")) is not int:
        raise OSError("public DNS resolver returned a malformed status")
    if payload["Status"] == 3:  # NXDOMAIN is a confirmed absent delegation.
        return set()
    if payload["Status"] != 0:
        raise OSError("public DNS resolver did not return a successful answer")
    answers = payload.get("Answer", [])
    if not isinstance(answers, list):
        raise OSError("public DNS resolver returned malformed answers")
    return {str(item.get("data", "")).rstrip(".") for item in answers
            if isinstance(item, dict) and item.get("type") == 5}


def report(hostname, acme_config, mock_status=None):
    challenge, target = public_delegation(hostname, acme_config)
    if mock_status is not None:
        status = mock_status
        if status not in ("present", "missing", "error"):
            raise ValueError("invalid test DNS status")
    else:
        try:
            status = "present" if target in doh_answers(challenge) else "missing"
        except (OSError, ValueError, json.JSONDecodeError) as error:
            print(f"Omnigent DNS-01 lookup error: {error}", file=sys.stderr)
            status = "error"
    if status == "present":
        print("Omnigent DNS-01: public CNAME verified; Caddy can acquire the certificate automatically.")
    elif status == "missing":
        print("WARNING: Omnigent DNS-01 public CNAME is ABSENT or not yet visible. "
              "HTTPS certificate acquisition cannot succeed until the public authoritative "
              "DNS zone delegates the exact name above. The private service remains active; "
              "Caddy will retry automatically after DNS propagates.", file=sys.stderr)
    else:
        print("WARNING: Omnigent DNS-01 public CNAME could not be verified. "
              "Check the record above in the public authoritative DNS zone. "
              "The private service remains active; certificate acquisition is not confirmed.",
              file=sys.stderr)
    print("Omnigent TLS: central Caddy acquires and renews the certificate; Omnigent does not.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--acme-config", required=True, type=Path)
    parser.add_argument("--mock-status", choices=("present", "missing", "error"),
                        help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        report(fqdn(args.hostname, "Omnigent hostname"), args.acme_config, args.mock_status)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"ERROR: cannot determine Omnigent DNS-01 delegation: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
