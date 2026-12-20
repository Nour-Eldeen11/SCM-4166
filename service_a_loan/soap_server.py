"""Internal SOAP 1.1 endpoint exposed by Service A (port 8001 by default).

- GET /soap?wsdl  -> Returns the WSDL 1.1 contract.
- POST /soap      -> Executes read-only GetCopyAvailability via Service B gRPC.
- Invalid XML or invalid resource ID -> HTTP 500 with SOAP 1.1 Fault envelope.
"""

from __future__ import annotations

import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape

import grpc
from lxml import etree

from config import AppConfig
from grpc_client import AvailabilityGrpcClient, GrpcClientError

logger = logging.getLogger("service_a.soap")

SOAP_ENV_NS = "http://schemas.xmlsoap.org/soap/envelope/"
TNS_NS = "http://scm4166.library.local/soap/availability"


def _build_soap_response(
    resource_id: str,
    title: str,
    initial_capacity: int,
    reserved_capacity: int,
    remaining_capacity: int,
) -> bytes:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="{SOAP_ENV_NS}">
  <soap:Body>
    <tns:GetCopyAvailabilityResponse xmlns:tns="{TNS_NS}">
      <tns:resourceId>{escape(resource_id)}</tns:resourceId>
      <tns:title>{escape(title)}</tns:title>
      <tns:initialCapacity>{initial_capacity}</tns:initialCapacity>
      <tns:reservedCapacity>{reserved_capacity}</tns:reservedCapacity>
      <tns:remainingCapacity>{remaining_capacity}</tns:remainingCapacity>
      <tns:source>ServiceB-gRPC</tns:source>
    </tns:GetCopyAvailabilityResponse>
  </soap:Body>
</soap:Envelope>"""
    return xml.encode("utf-8")


def _build_soap_fault(faultcode: str, faultstring: str, detail: str) -> bytes:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="{SOAP_ENV_NS}">
  <soap:Body>
    <soap:Fault>
      <faultcode>{escape(faultcode)}</faultcode>
      <faultstring>{escape(faultstring)}</faultstring>
      <detail>
        <error>{escape(detail)}</error>
      </detail>
    </soap:Fault>
  </soap:Body>
</soap:Envelope>"""
    return xml.encode("utf-8")


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def handle_soap_request(
    body_bytes: bytes, grpc_client: AvailabilityGrpcClient
) -> tuple[int, bytes]:
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        root = etree.fromstring(body_bytes, parser=parser)
    except etree.XMLSyntaxError as exc:
        return 500, _build_soap_fault(
            "soap:Client", "Malformed SOAP XML request", str(exc)
        )

    body_el = None
    for child in root:
        if _local_name(child.tag) == "Body":
            body_el = child
            break

    if body_el is None or len(body_el) == 0:
        return 500, _build_soap_fault(
            "soap:Client",
            "Missing SOAP Body",
            "SOAP Envelope must include a Body with GetCopyAvailabilityRequest.",
        )

    req_el = body_el[0]
    if _local_name(req_el.tag) != "GetCopyAvailabilityRequest":
        return 500, _build_soap_fault(
            "soap:Client",
            "Unsupported SOAP operation",
            f"Expected GetCopyAvailabilityRequest, got '{_local_name(req_el.tag)}'.",
        )

    resource_id = None
    for elem in req_el:
        if _local_name(elem.tag) == "resourceId":
            resource_id = (elem.text or "").strip()
            break

    if not resource_id:
        return 500, _build_soap_fault(
            "soap:Client",
            "Invalid resource ID",
            "Element <resourceId> is required and must not be empty.",
        )

    try:
        snap = grpc_client.get_availability(resource_id)
    except GrpcClientError as exc:
        faultcode = (
            "soap:Client"
            if exc.code in (grpc.StatusCode.NOT_FOUND, grpc.StatusCode.INVALID_ARGUMENT)
            else "soap:Server"
        )
        return 500, _build_soap_fault(
            faultcode,
            f"Availability lookup failed for '{resource_id}'",
            f"{exc.code.name}: {exc.details}",
        )

    return 200, _build_soap_response(
        resource_id=snap.resource_id,
        title=snap.title,
        initial_capacity=snap.initial_capacity,
        reserved_capacity=snap.reserved_capacity,
        remaining_capacity=snap.remaining_capacity,
    )


def create_soap_server(cfg: AppConfig, grpc_client: AvailabilityGrpcClient) -> ThreadingHTTPServer:
    with open(cfg.wsdl_path, "r", encoding="utf-8") as fh:
        wsdl_bytes = fh.read().encode("utf-8")

    class SoapHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            logger.info("SOAP %s - %s", self.address_string(), format % args)

        def _send_xml(self, status_code: int, payload: bytes) -> None:
            self.send_response(status_code)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                body = b'{"status":"ok","service":"service-a-soap"}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            params = parse_qs(parsed.query, keep_blank_values=True)
            if parsed.path == "/soap" and ("wsdl" in params or "WSDL" in params):
                self._send_xml(200, wsdl_bytes)
                return

            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/soap":
                self.send_response(404)
                self.end_headers()
                return

            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length)
            status_code, response_xml = handle_soap_request(raw_body, grpc_client)
            self._send_xml(status_code, response_xml)

    return ThreadingHTTPServer((cfg.soap_bind_host, cfg.soap_port), SoapHandler)


def start_soap_server_background(
    cfg: AppConfig, grpc_client: AvailabilityGrpcClient
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    server = create_soap_server(cfg, grpc_client)
    thread = threading.Thread(
        target=server.serve_forever, name="service-a-soap-server", daemon=True
    )
    thread.start()
    logger.info(
        "Service A internal SOAP 1.1 endpoint listening on http://%s:%d/soap (WSDL at ?wsdl)",
        cfg.soap_bind_host,
        cfg.soap_port,
    )
    return server, thread
