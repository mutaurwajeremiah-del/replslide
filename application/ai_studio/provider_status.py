"""Single pure source of truth for AI Studio provider status (Build File §3.3, R2-1).

Every view that shows provider state (header, sidebar, popover, and AIStudioDialog)
calls ``describe_provider_status`` (directly or via ``AIStudioService.provider_status``)
so they can never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from domain.ai_studio.models import StudioSettings
from ui.labels import ai_studio as ai_labels

PROVIDER_DISPLAY_NAMES: dict[str, str] = {
    "none": "Nothing (stop and show the error)",
    "local_offline": "Offline draft (no AI)",
    "gemini": "Gemini",
    "openai_compatible": "OpenAI-compatible",
    "anthropic": "Anthropic (Claude)",
    "ollama_local": "Ollama on this computer",
}

_LOCAL_NETWORK_PROVIDERS = {"ollama_local"}
_KEYED_PROVIDERS = {"gemini", "openai_compatible", "anthropic"}


@dataclass(frozen=True)
class ProviderStatusSummary:
    """Fixed 3-line provider status block shared by every AI Studio surface."""

    provider_id: str
    selected_provider: str
    will_run_on: str
    network_permission: str
    can_run_online: bool

    @property
    def lines(self) -> tuple[str, str, str]:
        return (
            f"{ai_labels.PROVIDER_LINE_SELECTED}: {self.selected_provider}",
            f"{ai_labels.PROVIDER_LINE_WILL_RUN}: {self.will_run_on}",
            f"{ai_labels.PROVIDER_LINE_NETWORK}: {self.network_permission}",
        )

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


def describe_provider_status(
    settings: StudioSettings,
    *,
    has_api_key: bool,
    requires_network: Optional[bool] = None,
    destination_host: str = "",
) -> ProviderStatusSummary:
    """Compute the canonical 3-line provider status block deterministically."""
    pid = (settings.provider_id or "local_offline").strip()
    display = PROVIDER_DISPLAY_NAMES.get(pid, pid)
    allow_net = bool(settings.allow_external_transmission)

    if requires_network is None:
        requires_network = pid != "local_offline"

    if not requires_network or pid == "local_offline":
        return ProviderStatusSummary(
            provider_id=pid,
            selected_provider=display,
            will_run_on="This computer (offline scaffold, no AI sent)",
            network_permission="Not needed (stays on this computer)",
            can_run_online=False,
        )

    if pid in _LOCAL_NETWORK_PROVIDERS:
        host = destination_host or "localhost:11434"
        if not allow_net:
            return ProviderStatusSummary(
                provider_id=pid,
                selected_provider=display,
                will_run_on="Offline draft (blocked — local network permission is off)",
                network_permission="Off (enable to call Ollama on this computer)",
                can_run_online=False,
            )
        return ProviderStatusSummary(
            provider_id=pid,
            selected_provider=display,
            will_run_on=f"Ollama on this computer ({host})",
            network_permission="Allowed — asks each time before sending",
            can_run_online=True,
        )

    # Cloud / remote API provider
    if not allow_net:
        return ProviderStatusSummary(
            provider_id=pid,
            selected_provider=display,
            will_run_on="Offline draft (blocked — network permission is off)",
            network_permission="Off (nothing leaves this computer)",
            can_run_online=False,
        )

    if pid in _KEYED_PROVIDERS and not has_api_key:
        return ProviderStatusSummary(
            provider_id=pid,
            selected_provider=display,
            will_run_on="Cannot run online yet (API key missing)",
            network_permission="On (asks each time before sending)",
            can_run_online=False,
        )

    target = f"{display} ({destination_host})" if destination_host else display
    return ProviderStatusSummary(
        provider_id=pid,
        selected_provider=display,
        will_run_on=target,
        network_permission="On (asks each time before sending)",
        can_run_online=True,
    )
