"""Resolve metric inputs into shared model and downstream invocations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    identifier: str
    artifacts: tuple[str, ...]
    inputs: tuple[str, ...] = ()


def plan_artifacts(required, providers, sources=("infrared", "visible")):
    """Providers are ordered by preference, with compatible native entries first."""
    available = set(sources)
    invocations = {}

    def require(artifact, chain):
        if artifact in available:
            return
        if artifact in chain:
            raise ValueError(f"Artifact dependency cycle: {artifact}")
        provider = next((item for item in providers if artifact in item.artifacts), None)
        if provider is None:
            raise ValueError(f"No compatible provider for {artifact}")
        for item in provider.inputs:
            require(item, (*chain, artifact))
        outputs = invocations.setdefault(provider.identifier, [])
        if artifact not in outputs:
            outputs.append(artifact)

    for artifact in dict.fromkeys(required):
        require(artifact, ())
    return [{"provider": provider, "artifacts": outputs}
            for provider, outputs in invocations.items()]
