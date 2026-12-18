"""Fakes of what the gateways call out to: the claude process and GitHub's OIDC token endpoint."""

import io
import json
import subprocess
from pathlib import Path


class ClaudeProcess:
    """A claude process whose waits time out, raise or end as `outcome` says, recording each identity token."""

    def __init__(
        self,
        popen,
        outcome,
    ):
        self.popen = popen
        self.outcome = outcome

    def communicate(
        self,
        timeout=None,
    ):
        """One wait for claude, with the gateway's `timeout`: its transcript and no stderr, once it ends."""
        process = self.popen.return_value
        token = self.popen.call_args.kwargs["env"].get("ANTHROPIC_IDENTITY_TOKEN_FILE")
        if token:
            self.popen.identity_tokens.append(
                Path(
                    token,
                ).read_text()
            )
        if process.communicate.call_count <= self.outcome.get("timeouts", 0):
            raise subprocess.TimeoutExpired(
                "claude",
                timeout or 0,
            )
        if self.outcome.get("interrupted"):
            raise self.outcome["interrupted"]
        process.returncode = process.poll.return_value = self.outcome.get("exit", 0)
        return self.outcome.get("out", "done"), None


class TokenEndpoint:
    """GitHub's OIDC token endpoint: gives its `replies` in turn, then "jwt-<n>" on its n-th call."""

    def __init__(
        self,
        replies,
    ):
        self.replies = list(replies)
        self.calls = 0

    def respond(
        self,
        url_request,
        **options,
    ):
        """The response to the gateway's request `url_request` (urlopen's other keywords in `options`)."""
        self.calls += 1
        reply = self.replies.pop(0) if self.replies else "jwt-%d" % self.calls
        if isinstance(reply, BaseException):
            raise reply
        return io.BytesIO(
            reply if isinstance(reply, bytes) else json.dumps({"value": reply}).encode(),
        )
