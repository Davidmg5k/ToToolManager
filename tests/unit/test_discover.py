"""Tests for service-method discovery."""

from to_tool_manager.core.shared.discover import MethodMeta, discover_methods


class SyncService:
    """Service with sync methods for testing."""

    def create(self, name: str) -> str:
        """Creates a resource."""
        return f"Created {name}"

    def get(self, id: int) -> dict:
        return {"id": id}


class AsyncService:
    """Service with async methods for testing."""

    async def create(self, name: str) -> str:
        """Creates an async resource."""
        return f"Created {name}"

    async def get(self, id: int) -> dict:
        return {"id": id}


class MixedService:
    """Service with sync and async methods."""

    def get(self, id: int) -> dict:
        return {"id": id}

    async def create(self, name: str) -> str:
        return f"Created {name}"


class PrivateMethodService:
    """Service with private methods."""

    def public_method(self) -> str:
        return "public"

    def _private_method(self) -> str:
        return "private"

    def __dunder_method(self) -> str:
        return "dunder"


class BaseService:
    """Base service with a public method to be inherited."""

    def inherited_method(self) -> str:
        return "inherited"


class ChildService(BaseService):
    """Subclass that does NOT redefine the inherited method."""

    def own_method(self) -> str:
        return "own"


class AttributeService:
    """Service with class attributes, properties and nested classes."""

    attribute = 42

    @property
    def prop(self) -> int:
        return 1

    class Nested:
        pass

    def real_method(self) -> str:
        return "real"


class TestDiscoverMethods:
    """Tests for discover_methods."""

    def test_discovers_sync_methods(self):
        methods = discover_methods(SyncService)
        names = [m.name for m in methods]
        assert names == sorted(names)
        assert "create" in names
        assert "get" in names

    def test_excludes_inherited_methods(self):
        methods = discover_methods(ChildService)
        assert [m.name for m in methods] == ["own_method"]

    def test_discovers_async_methods(self):
        methods = discover_methods(AsyncService)
        for m in methods:
            assert m.is_async is True

    def test_detects_sync_methods(self):
        methods = discover_methods(SyncService)
        for m in methods:
            assert m.is_async is False

    def test_mixed_service_methods(self):
        methods = discover_methods(MixedService)
        by_name = {m.name: m for m in methods}
        assert by_name["get"].is_async is False
        assert by_name["create"].is_async is True

    def test_excludes_private_and_dunder_methods(self):
        names = [m.name for m in discover_methods(PrivateMethodService)]
        assert names == ["public_method"]

    def test_ignores_attributes_properties_and_nested_classes(self):
        names = [m.name for m in discover_methods(AttributeService)]
        assert names == ["real_method"]

    def test_extracts_docstring(self):
        by_name = {m.name: m for m in discover_methods(SyncService)}
        assert by_name["create"].docstring == "Creates a resource."
        assert by_name["get"].docstring is None

    def test_excludes_self_from_parameters(self):
        by_name = {m.name: m for m in discover_methods(SyncService)}
        assert "self" not in by_name["create"].parameters
        assert "name" in by_name["create"].parameters

    def test_returns_list_of_method_meta(self):
        methods = discover_methods(SyncService)
        assert isinstance(methods, list)
        for m in methods:
            assert isinstance(m, MethodMeta)

    def test_unresolvable_annotation_falls_back_to_raw_signature(self):
        class UnresolvableAnnotations:
            def run(self, item: "NotDefinedAnywhere") -> None:  # noqa: F821
                return None

        methods = discover_methods(UnresolvableAnnotations)
        assert [m.name for m in methods] == ["run"]
        assert methods[0].parameters["item"].annotation == "NotDefinedAnywhere"

    def test_string_annotations_are_resolved_in_user_module(self):
        from tests.unit.test_tool_factory import FutureService

        methods = discover_methods(FutureService)
        annotation = methods[0].parameters["payload"].annotation
        assert annotation.__name__ == "Payload"
        assert methods[0].return_annotation is str
