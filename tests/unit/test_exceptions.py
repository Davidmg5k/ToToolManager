"""Tests for the exception hierarchy and messages."""

from __future__ import annotations

import pytest

from to_tool_manager import (
    ConfigurationError,
    HitlError,
    InvalidApprovalDecisionError,
    InvalidMiddlewareError,
    InvalidSourceError,
    MiddlewareError,
    SelfDisableMiddlewareError,
    ServiceError,
    ToolNameConflictError,
    TTMError,
    UnknownEntityMethodError,
)


class TestHierarchy:
    def test_all_errors_inherit_ttm_error(self):
        errors = [
            ConfigurationError("x"),
            InvalidSourceError("cls"),
            UnknownEntityMethodError("Ent", "m"),
            ToolNameConflictError("dup"),
            SelfDisableMiddlewareError("Mw"),
            ServiceError("x"),
            MiddlewareError("x"),
            InvalidMiddlewareError("int"),
        ]
        assert all(isinstance(err, TTMError) for err in errors)

    def test_configuration_errors(self):
        assert issubclass(InvalidSourceError, ConfigurationError)
        assert issubclass(UnknownEntityMethodError, ConfigurationError)
        assert issubclass(ToolNameConflictError, ConfigurationError)
        assert issubclass(SelfDisableMiddlewareError, ConfigurationError)

    def test_middleware_errors(self):
        assert issubclass(InvalidMiddlewareError, MiddlewareError)

    def test_hitl_errors(self):
        assert issubclass(HitlError, TTMError)
        assert issubclass(InvalidApprovalDecisionError, HitlError)
        assert isinstance(InvalidApprovalDecisionError("int"), TTMError)


class TestMessages:
    def test_invalid_source_without_detail(self):
        error = InvalidSourceError("class")
        assert error.source_type == "class"
        assert error.detail is None
        assert str(error) == "Unsupported entity source of type 'class'."

    def test_invalid_source_with_detail(self):
        error = InvalidSourceError("class", "Pass an instance.")
        assert error.detail == "Pass an instance."
        assert str(error) == (
            "Unsupported entity source of type 'class'. Pass an instance."
        )

    def test_unknown_entity_method_lists_available(self):
        error = UnknownEntityMethodError("Carro", "volar", ["avanzar", "recargar"])
        assert error.entity_name == "Carro"
        assert error.method_name == "volar"
        assert error.available == ("avanzar", "recargar")
        assert str(error) == (
            "'volar' is not a public method of Carro. "
            "Available methods: avanzar, recargar."
        )

    def test_unknown_entity_method_without_available(self):
        error = UnknownEntityMethodError("Carro", "volar")
        assert error.available == ()
        assert "Available methods: <none>." in str(error)

    def test_tool_name_conflict(self):
        error = ToolNameConflictError("pagar")
        assert error.tool_name == "pagar"
        assert "Duplicate tool name 'pagar'" in str(error)
        assert "prefix=True" in str(error)

    def test_tool_name_conflict_with_detail(self):
        error = ToolNameConflictError("pagar", "Extra context.")
        assert str(error).endswith("Extra context.")

    def test_self_disable_middleware(self):
        error = SelfDisableMiddlewareError("Audit")
        assert error.middleware_name == "Audit"
        assert "Audit" in str(error)
        assert "outer layer" in str(error)

    def test_invalid_middleware(self):
        error = InvalidMiddlewareError("str")
        assert error.got_type == "str"
        assert str(error) == "Expected a Middleware instance, got 'str'."

    def test_invalid_approval_decision(self):
        error = InvalidApprovalDecisionError("int")
        assert error.got_type == "int"
        assert "None" in str(error)
        assert "ToolApproved" in str(error)
        assert "'int'" in str(error)
