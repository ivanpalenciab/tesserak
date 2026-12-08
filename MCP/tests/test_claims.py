"""Pruebas de paridad RBAC y aislamiento por sucursal respecto a backend/internal/auth/jwt.go."""

from __future__ import annotations

from tesserak_mcp.auth.claims import (
    ROL_ADMIN_SUCURSAL,
    ROL_ADMINISTRADOR,
    ROL_ASESOR_COMERCIAL,
    ROL_GESTOR_COMPRAS,
    ROL_GESTOR_VENTAS,
    ROL_USUARIO,
    Claims,
)


def test_admin_permissions_and_all_branches() -> None:
    c = Claims(sub=1, empresa_id=10, roles=[ROL_ADMINISTRADOR], es_administrador=True)

    assert c.is_admin() is True
    assert c.can_manage_users() is True
    assert c.has_full_operational_access() is True
    assert c.can_access_compras() is True
    assert c.can_delete_compras() is True
    assert c.can_access_crm() is True
    assert c.can_access_ventas() is True
    assert c.can_delete_ventas() is True
    assert c.can_manage_terceros_full() is True
    assert c.can_manage_terceros_cliente() is True
    assert c.is_only_terceros_cliente() is False
    assert c.can_manage_operacion() is True
    assert c.is_only_gestor_ventas() is False
    assert c.is_only_asesor_comercial() is False
    assert c.allowed_sucursal_ids() is None
    assert c.has_sucursal(999) is True
    assert c.has_sucursal(0) is False


def test_admin_sucursal_permissions_and_branch_isolation() -> None:
    c = Claims(
        sub=2,
        empresa_id=10,
        sucursal_id=5,
        sucursal_ids=[5, 6],
        roles=[ROL_ADMIN_SUCURSAL],
        es_admin_sucursal=True,
    )

    assert c.is_admin() is False
    assert c.is_admin_sucursal() is True
    assert c.can_manage_users() is True
    assert c.has_full_operational_access() is True
    assert c.allowed_sucursal_ids() == [5, 6]
    assert c.has_sucursal(5) is True
    assert c.has_sucursal(6) is True
    assert c.has_sucursal(7) is False


def test_usuario_estandar_permissions() -> None:
    c = Claims(sub=3, empresa_id=10, sucursal_id=2, sucursal_ids=[2], roles=[ROL_USUARIO])

    assert c.is_admin() is False
    assert c.can_manage_users() is False
    assert c.has_full_operational_access() is True
    assert c.can_access_ventas() is True
    assert c.can_delete_ventas() is True
    assert c.can_access_compras() is True
    assert c.can_delete_compras() is True
    assert c.can_access_crm() is True
    assert c.can_manage_operacion() is True


def test_gestor_ventas_only() -> None:
    c = Claims(
        sub=4,
        empresa_id=10,
        sucursal_id=1,
        sucursal_ids=[1],
        roles=[ROL_GESTOR_VENTAS],
        es_gestor_ventas=True,
    )

    assert c.has_full_operational_access() is False
    assert c.is_only_gestor_ventas() is True
    assert c.can_access_ventas() is True
    assert c.can_delete_ventas() is False
    assert c.can_manage_terceros_cliente() is True
    assert c.is_only_terceros_cliente() is True
    assert c.can_manage_terceros_full() is False
    assert c.can_access_compras() is False
    assert c.can_access_crm() is False
    assert c.can_manage_operacion() is False


def test_asesor_comercial_only() -> None:
    c = Claims(
        sub=5,
        empresa_id=10,
        sucursal_id=1,
        sucursal_ids=[1],
        roles=[ROL_ASESOR_COMERCIAL],
        es_asesor_comercial=True,
    )

    assert c.has_full_operational_access() is False
    assert c.is_only_asesor_comercial() is True
    assert c.can_access_crm() is True
    assert c.can_access_ventas() is False
    assert c.can_access_compras() is False
    assert c.can_manage_terceros_cliente() is False
    assert c.can_manage_operacion() is False


def test_gestor_compras_only() -> None:
    c = Claims(
        sub=6,
        empresa_id=10,
        sucursal_id=1,
        sucursal_ids=[1],
        roles=[ROL_GESTOR_COMPRAS],
        es_gestor_compras=True,
    )

    assert c.has_full_operational_access() is False
    assert c.can_access_compras() is True
    assert c.can_delete_compras() is False
    assert c.can_access_ventas() is False
    assert c.can_access_crm() is False
    assert c.can_manage_operacion() is False


def test_multi_role_additive_union() -> None:
    c = Claims(
        sub=7,
        empresa_id=10,
        sucursal_id=1,
        sucursal_ids=[1],
        roles=[ROL_GESTOR_VENTAS, ROL_ASESOR_COMERCIAL, ROL_GESTOR_COMPRAS],
        es_gestor_ventas=True,
        es_asesor_comercial=True,
        es_gestor_compras=True,
    )

    assert c.has_full_operational_access() is False
    assert c.can_access_ventas() is True
    assert c.can_access_crm() is True
    assert c.can_access_compras() is True
    assert c.can_manage_terceros_cliente() is True
    assert c.can_delete_ventas() is False
    assert c.can_delete_compras() is False
    assert c.can_manage_operacion() is False


def test_fail_closed_sucursales_when_none_assigned() -> None:
    c = Claims(sub=8, empresa_id=10, roles=[ROL_USUARIO])
    assert c.allowed_sucursal_ids() == [-1]
    assert c.has_sucursal(1) is False

    c_fallback = Claims(sub=9, empresa_id=10, sucursal_id=4, roles=[ROL_USUARIO])
    assert c_fallback.allowed_sucursal_ids() == [4]
    assert c_fallback.has_sucursal(4) is True
    assert c_fallback.has_sucursal(5) is False


def test_case_insensitive_role_detection() -> None:
    c = Claims(sub=10, empresa_id=1, roles=["administrador"])
    assert c.is_admin() is True
