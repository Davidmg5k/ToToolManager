"""Build pydantic-ai tool wrappers for service methods."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any

from to_tool_manager.core.shared.discover import MethodMeta


def make_tool(
    service_name: str,
    method_meta: MethodMeta,
    instance: Any,
) -> Callable[..., Any]:
    """Create a pydantic-ai compatible wrapper for a service method.

    The wrapper:

    - closes over the service ``instance`` and calls the method bound to it
      with keyword arguments (no dependency container or ``RunContext``);
    - converts exceptions raised by the method into an error string
      ``"Error in <service>.<method>: <Type>: <message>"``;
    - carries the resolved parameter list and annotations as an explicit
      ``inspect.Signature`` so pydantic-ai builds the correct JSON schema.

    Precondition: ``instance`` is the live service instance and
    ``method_meta`` was discovered from its class.
    Postcondition: returns a sync wrapper for a sync method or an async
    wrapper for an async method (or one already wrapped by middleware).

    Args:
        service_name: Name of the service, used in wrapper names and error
            strings.
        method_meta: Metadata of the discovered method.
        instance: Live instance the method is bound to.

    Returns:
        Wrapper function suitable for ``pydantic_ai.tools.Tool``.
    """
    method_func = method_meta.func
    method_name = method_meta.name
    bound = method_func.__get__(instance, type(instance))

    is_effectively_async = inspect.iscoroutinefunction(method_func)

    if is_effectively_async:

        async def async_wrapper(**kwargs: Any) -> Any:
            try:
                return await bound(**kwargs)
            except Exception as e:  # noqa: BLE001 - contract: errors become tool strings
                return f"Error in {service_name}.{method_name}: {type(e).__name__}: {e}"

        wrapper: Callable[..., Any] = async_wrapper
    else:

        def sync_wrapper(**kwargs: Any) -> Any:
            try:
                return bound(**kwargs)
            except Exception as e:  # noqa: BLE001 - contract: errors become tool strings
                return f"Error in {service_name}.{method_name}: {type(e).__name__}: {e}"

        wrapper = sync_wrapper

    # Preserve original method metadata.
    wrapper.__name__ = method_name
    wrapper.__qualname__ = f"{service_name}.{method_name}"
    wrapper.__module__ = method_func.__module__
    if method_meta.docstring:
        wrapper.__doc__ = method_meta.docstring

    # Build explicit signature so pydantic-ai generates the correct JSON schema.
    # Without it, inspect.signature() sees **kwargs and the LLM does not see the
    # real parameters. Annotations come from ``method_meta`` (already resolved),
    # so string annotations from ``from __future__ import annotations`` work.
    sig_params = [
        param.replace(kind=inspect.Parameter.KEYWORD_ONLY)
        for param in method_meta.parameters.values()
    ]
    annotations: dict[str, Any] = {
        name: param.annotation
        for name, param in method_meta.parameters.items()
        if param.annotation is not inspect.Parameter.empty
    }
    wrapper.__signature__ = inspect.Signature(
        sig_params, return_annotation=method_meta.return_annotation
    )
    annotations["return"] = method_meta.return_annotation
    wrapper.__annotations__ = annotations

    return wrapper
