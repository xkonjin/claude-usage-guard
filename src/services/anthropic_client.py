"""Anthropic API client for proxying requests."""

import httpx
from typing import Any, AsyncIterator, Dict, Optional, Tuple

from ..config import get_config


class AnthropicClient:
    """Client for making requests to the upstream Anthropic API (or Quotio proxy)."""

    def __init__(self):
        self._client: Optional[httpx.AsyncClient] = None

    async def get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            config = get_config()
            self._client = httpx.AsyncClient(
                base_url=config.upstream.base_url,
                timeout=httpx.Timeout(config.upstream.timeout_seconds),
            )
        return self._client

    async def close(self):
        if self._client:
            await self._client.aclose()
            self._client = None

    def _prepare_headers(self, headers: Dict[str, str]) -> Dict[str, str]:
        """Prepare headers for upstream request."""
        config = get_config()

        # Start with incoming headers
        prepared = dict(headers)

        # Remove hop-by-hop headers
        for header in ["host", "connection", "keep-alive", "transfer-encoding"]:
            prepared.pop(header, None)
            prepared.pop(header.title(), None)

        # Add auth if configured and not already present
        if config.upstream.auth_token and "authorization" not in [
            h.lower() for h in prepared
        ]:
            prepared["Authorization"] = f"Bearer {config.upstream.auth_token}"

        return prepared

    async def messages(
        self,
        request_body: Dict[str, Any],
        headers: Dict[str, str],
    ) -> Tuple[int, Dict[str, Any], Dict[str, str]]:
        """Send a messages request and return (status, body, headers)."""
        client = await self.get_client()
        prepared_headers = self._prepare_headers(headers)

        response = await client.post(
            "/v1/messages",
            json=request_body,
            headers=prepared_headers,
        )

        response_headers = dict(response.headers)

        try:
            response_body = response.json()
        except Exception:
            response_body = {"error": "Failed to parse response", "text": response.text}

        return response.status_code, response_body, response_headers

    async def messages_stream(
        self,
        request_body: Dict[str, Any],
        headers: Dict[str, str],
    ) -> AsyncIterator[Tuple[str, Optional[Dict[str, Any]]]]:
        """Stream a messages request, yielding (event_type, data) tuples."""
        client = await self.get_client()
        prepared_headers = self._prepare_headers(headers)

        async with client.stream(
            "POST",
            "/v1/messages",
            json=request_body,
            headers=prepared_headers,
        ) as response:
            # Yield initial response info
            if response.status_code != 200:
                body = await response.aread()
                yield "error", {"status": response.status_code, "body": body.decode()}
                return

            buffer = ""
            async for chunk in response.aiter_text():
                buffer += chunk
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    line = line.strip()
                    if not line:
                        continue
                    if line.startswith("event:"):
                        event_type = line[6:].strip()
                    elif line.startswith("data:"):
                        data_str = line[5:].strip()
                        if data_str:
                            try:
                                import json

                                data = json.loads(data_str)
                                yield event_type, data
                            except Exception:
                                yield event_type, {"raw": data_str}


# Global client instance
_client: Optional[AnthropicClient] = None


def get_anthropic_client() -> AnthropicClient:
    global _client
    if _client is None:
        _client = AnthropicClient()
    return _client


async def close_anthropic_client():
    global _client
    if _client:
        await _client.close()
        _client = None
