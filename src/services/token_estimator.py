"""Token estimation for pre-request budget checking."""

from typing import Any, Dict, List, Optional

try:
    import tiktoken

    TIKTOKEN_AVAILABLE = True
except ImportError:
    TIKTOKEN_AVAILABLE = False


# Rough approximation: 1 token ≈ 4 characters for English text
CHARS_PER_TOKEN = 4


def estimate_tokens_simple(text: str) -> int:
    """Simple character-based token estimation."""
    return max(1, len(text) // CHARS_PER_TOKEN)


def estimate_tokens_tiktoken(text: str) -> int:
    """Estimate tokens using tiktoken (cl100k_base encoding)."""
    if not TIKTOKEN_AVAILABLE:
        return estimate_tokens_simple(text)

    try:
        enc = tiktoken.get_encoding("cl100k_base")
        return len(enc.encode(text))
    except Exception:
        return estimate_tokens_simple(text)


def estimate_message_tokens(messages: List[Dict[str, Any]]) -> int:
    """Estimate tokens for a list of messages."""
    total = 0

    for msg in messages:
        # Role overhead
        total += 4  # Approximate overhead for role marker

        # Content
        content = msg.get("content", "")
        if isinstance(content, str):
            total += estimate_tokens_tiktoken(content)
        elif isinstance(content, list):
            # Multi-part content (text + images)
            for part in content:
                if isinstance(part, dict):
                    if part.get("type") == "text":
                        total += estimate_tokens_tiktoken(part.get("text", ""))
                    elif part.get("type") == "image":
                        # Images are roughly 1000 tokens
                        total += 1000
                elif isinstance(part, str):
                    total += estimate_tokens_tiktoken(part)

    return total


def estimate_request_tokens(
    messages: List[Dict[str, Any]],
    system: Optional[str] = None,
    max_tokens: int = 4096,
) -> int:
    """Estimate total tokens for a request (input + potential output)."""
    input_tokens = estimate_message_tokens(messages)

    if system:
        input_tokens += estimate_tokens_tiktoken(system)

    # Add some overhead for message structure
    input_tokens += 20

    # Total = input + max possible output
    # But for budget checking, we use a more conservative estimate
    # Assume average response is 50% of max_tokens
    estimated_output = max_tokens // 2

    return input_tokens + estimated_output


class TokenEstimator:
    """Service for estimating request token usage."""

    def estimate(
        self,
        messages: List[Dict[str, Any]],
        system: Optional[str] = None,
        max_tokens: int = 4096,
    ) -> int:
        """Estimate tokens for a request."""
        return estimate_request_tokens(messages, system, max_tokens)

    def estimate_from_request(self, request_body: Dict[str, Any]) -> int:
        """Estimate tokens from a full request body."""
        messages = request_body.get("messages", [])
        system = request_body.get("system")
        max_tokens = request_body.get("max_tokens", 4096)

        return self.estimate(messages, system, max_tokens)


# Global estimator
_estimator: Optional[TokenEstimator] = None


def get_token_estimator() -> TokenEstimator:
    global _estimator
    if _estimator is None:
        _estimator = TokenEstimator()
    return _estimator
