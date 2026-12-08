"""Safe HTTP GET tool with DNS-rebinding, TOCTOU, SSRF, and response size protections."""

import asyncio
import ipaddress
import socket
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

import httpx

from src.app.core.logging import get_logger
from src.app.tools.base import BaseTool, ToolResult

logger = get_logger(__name__)


class SafeHTTPGetTool(BaseTool):
    """Safely executes HTTP GET requests against explicitly allowlisted domains."""

    name: str = "http_get"
    requires_sensitive_permission: bool = True
    description: str = (
        "Performs a safe HTTP GET request to a permitted domain. "
        "Guards against SSRF, DNS-rebinding, and redirects. "
        "Example: 'https://httpbin.org/get' or 'https://api.github.com/zen'."
    )
    parameters_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "The absolute HTTP or HTTPS URL to fetch.",
            }
        },
        "required": ["url"],
    }

    def __init__(
        self,
        allowed_domains: List[str],
        timeout: float = 10.0,
        max_size_bytes: int = 100_000,
    ):
        self.allowed_domains = [d.lower().strip() for d in allowed_domains if d.strip()]
        self.timeout = timeout
        self.max_size_bytes = max_size_bytes

    def _is_domain_allowed(self, hostname: str) -> bool:
        """Verify that the target hostname is present in the domain allowlist."""
        normalized_host = hostname.lower()
        for allowed in self.allowed_domains:
            if normalized_host == allowed or normalized_host.endswith("." + allowed):
                return True
        return False

    def _validate_ip(self, ip_str: str) -> Optional[str]:
        """Check if an IP address belongs to private, loopback, or reserved ranges."""
        try:
            ip = ipaddress.ip_address(ip_str)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                return f"Forbidden IP address range: {ip_str}"
            if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                mapped = ip.ipv4_mapped
                if (
                    mapped.is_private
                    or mapped.is_loopback
                    or mapped.is_link_local
                    or mapped.is_multicast
                    or mapped.is_reserved
                    or mapped.is_unspecified
                ):
                    return f"Forbidden IPv4-mapped IPv6 address range: {ip_str}"
        except ValueError:
            return f"Invalid IP address format: {ip_str}"
        return None

    async def _validate_and_resolve_url(
        self, url: str
    ) -> Tuple[Optional[str], Optional[Dict[str, str]]]:
        """Validate URL scheme, credentials, domain allowlist, and resolve DNS without blocking.

        Returns:
            Tuple of (error_message_or_none, pinned_target_info_or_none).
        """
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
            return "Malformed URL: contains control characters", None

        try:
            parsed = urlparse(url)
        except Exception as e:
            return f"Malformed URL: {str(e)}", None

        if parsed.scheme not in ("http", "https"):
            return (
                f"Invalid URL scheme '{parsed.scheme}'. Only 'http' and 'https' are permitted.",
                None,
            )

        if parsed.username is not None or parsed.password is not None:
            return "URLs containing embedded credentials are not permitted.", None

        hostname = parsed.hostname
        if not hostname:
            return "URL is missing a valid hostname", None

        # Reject raw IP addresses in hostname unless explicitly listed in allowed domains
        try:
            ipaddress.ip_address(hostname)
            if hostname.lower() not in self.allowed_domains:
                return (
                    f"Direct IP addresses ({hostname}) are not permitted "
                    "unless explicitly allowlisted.",
                    None,
                )
        except ValueError:
            pass

        # Check domain allowlist
        if not self._is_domain_allowed(hostname):
            return (
                f"Domain '{hostname}' is not in the allowed domains list: {self.allowed_domains}",
                None,
            )

        # DNS-Rebinding Protection: Offload DNS resolution and inspect all resolved IPs
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            addr_info = await asyncio.to_thread(
                socket.getaddrinfo, hostname, port, 0, socket.SOCK_STREAM
            )
            if not addr_info:
                return f"Could not resolve host '{hostname}'", None

            validated_ips: List[str] = []
            for addr in addr_info:
                ip_str = addr[4][0]
                ip_error = self._validate_ip(ip_str)
                if ip_error:
                    return f"SSRF Security Violation: {ip_error} (resolved from {hostname})", None
                validated_ips.append(ip_str)

            pinned_ip = validated_ips[0]
            ip_obj = ipaddress.ip_address(pinned_ip)
            ip_host = f"[{pinned_ip}]" if ip_obj.version == 6 else pinned_ip
            pinned_netloc = f"{ip_host}:{port}" if parsed.port else ip_host
            pinned_url = urlunparse(
                (
                    parsed.scheme,
                    pinned_netloc,
                    parsed.path,
                    parsed.params,
                    parsed.query,
                    "",
                )
            )
            host_header = f"{hostname}:{parsed.port}" if parsed.port else hostname
            return None, {
                "pinned_url": pinned_url,
                "host_header": host_header,
                "sni_hostname": hostname,
                "scheme": parsed.scheme,
            }
        except socket.gaierror as dns_err:
            return f"DNS resolution failed for host '{hostname}': {str(dns_err)}", None

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Execute a safe HTTP GET request with DNS pinning, size, and redirect protections."""
        from src.app.observability import set_span_attributes, trace_tool_execution

        async with trace_tool_execution(tool_name=self.name, tool_type="native") as span:
            url = kwargs.get("url", "")
            if not url or not isinstance(url, str):
                set_span_attributes(span, {"status": "error", "error_category": "invalid_input"})
                return ToolResult(
                    success=False,
                    error="Invalid input: 'url' must be a non-empty string",
                )

            url = url.strip()
            validation_error, target_info = await self._validate_and_resolve_url(url)
            if validation_error or target_info is None:
                logger.warning("SafeHTTPGetTool rejected request to %s: %s", url, validation_error)
                set_span_attributes(span, {"status": "error", "error_category": "validation_error"})
                return ToolResult(success=False, error=validation_error)

            logger.info("Executing Safe HTTP GET request to %s", url)

            try:
                stream_kwargs: Dict[str, Any] = {
                    "headers": {"Host": target_info["host_header"]},
                }
                if target_info["scheme"] == "https":
                    stream_kwargs["extensions"] = {"sni_hostname": target_info["sni_hostname"]}

                # Disable redirects to prevent redirect-based SSRF attacks and connect to pinned IP
                # so no second DNS resolution (TOCTOU DNS rebinding) can occur.
                async with httpx.AsyncClient(
                    follow_redirects=False,
                    timeout=self.timeout,
                ) as client:
                    async with client.stream(
                        "GET", target_info["pinned_url"], **stream_kwargs
                    ) as response:
                        content_chunks = []
                        bytes_read = 0
                        truncated = False

                        async for chunk in response.aiter_bytes():
                            bytes_read += len(chunk)
                            if bytes_read > self.max_size_bytes:
                                remaining = self.max_size_bytes - (bytes_read - len(chunk))
                                if remaining > 0:
                                    content_chunks.append(chunk[:remaining])
                                truncated = True
                                break
                            content_chunks.append(chunk)

                        raw_body = b"".join(content_chunks)
                        body_text = raw_body.decode("utf-8", errors="replace")

                        result_data = {
                            "url": url,
                            "status_code": response.status_code,
                            "truncated": truncated,
                            "bytes_read": len(raw_body),
                            "content": body_text,
                        }

                        if 300 <= response.status_code < 400:
                            location = response.headers.get("location", "")
                            result_data["note"] = (
                                f"Redirect to '{location}' was not followed for security reasons."
                            )

                        set_span_attributes(
                            span,
                            {
                                "status": "success",
                                "http.status_code": response.status_code,
                                "bytes_read": len(raw_body),
                            },
                        )
                        return ToolResult(success=True, data=result_data)

            except httpx.TimeoutException:
                logger.warning("HTTP request to %s timed out after %ss", url, self.timeout)
                set_span_attributes(span, {"status": "error", "error_category": "timeout"})
                return ToolResult(
                    success=False,
                    error=f"HTTP request timed out after {self.timeout} seconds",
                )
            except httpx.RequestError as req_err:
                logger.warning("HTTP request to %s failed: %s", url, str(req_err))
                set_span_attributes(span, {"status": "error", "error_category": "connection_error"})
                return ToolResult(
                    success=False,
                    error=f"HTTP connection error: {str(req_err)}",
                )
            except Exception as ex:
                logger.error("Unexpected error in SafeHTTPGetTool for %s: %s", url, str(ex))
                set_span_attributes(span, {"status": "error", "error_category": "unexpected_error"})
                return ToolResult(success=False, error=f"Unexpected HTTP tool error: {str(ex)}")
