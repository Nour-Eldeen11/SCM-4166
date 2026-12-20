"""Executable SOAP 1.1 client for Service A (internal port 8001)."""

from __future__ import annotations

import argparse
import sys

import httpx

SOAP_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"
               xmlns:tns="http://scm4166.library.local/soap/availability">
  <soap:Body>
    <tns:GetCopyAvailabilityRequest>
      <tns:resourceId>{resource_id}</tns:resourceId>
    </tns:GetCopyAvailabilityRequest>
  </soap:Body>
</soap:Envelope>
"""


def call_soap(url: str, resource_id: str) -> tuple[int, str]:
    body = SOAP_TEMPLATE.format(resource_id=resource_id)
    headers = {
        "Content-Type": "text/xml; charset=utf-8",
        "SOAPAction": "http://scm4166.library.local/soap/availability/GetCopyAvailability",
    }
    resp = httpx.post(url, content=body.encode("utf-8"), headers=headers, timeout=5.0)
    return resp.status_code, resp.text


def main() -> None:
    parser = argparse.ArgumentParser(description="Call Service A SOAP 1.1 GetCopyAvailability")
    parser.add_argument("--url", default="http://127.0.0.1:8001/soap")
    parser.add_argument("--resource", required=True, help="Resource ID (e.g. 4166-R1 or 9999-BAD)")
    args = parser.parse_args()

    status_code, xml_text = call_soap(args.url, args.resource)
    print(f"HTTP Status: {status_code}")
    print(xml_text)
    if status_code != 200:
        sys.exit(2)


if __name__ == "__main__":
    main()
