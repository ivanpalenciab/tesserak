"""Fake de base de datos en memoria para probar todas las reglas de AuthService sin PostgreSQL."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import bcrypt


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=4)).decode("utf-8")


@dataclass
class FakeDB:
    """Simula las tablas de autenticación de Tesserak en memoria."""

    empresas: list[dict[str, Any]] = field(default_factory=list)
    sucursales: list[dict[str, Any]] = field(default_factory=list)
    usuarios: list[dict[str, Any]] = field(default_factory=list)
    roles_sistema: list[dict[str, Any]] = field(default_factory=list)
    usuario_roles: list[dict[str, Any]] = field(default_factory=list)
    usuario_sucursales: list[dict[str, Any]] = field(default_factory=list)
    modulos: list[dict[str, Any]] = field(default_factory=list)
    modulo_empresa: list[dict[str, Any]] = field(default_factory=list)
    healthy: bool = True

    def ping(self) -> bool:
        return self.healthy

    @contextmanager
    def connection(self):
        yield _FakeConnection(self)


class _FakeConnection:
    def __init__(self, db: FakeDB) -> None:
        self._db = db

    @contextmanager
    def cursor(self):
        yield _FakeCursor(self._db)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None


class _FakeCursor:
    def __init__(self, db: FakeDB) -> None:
        self._db = db
        self._rows: list[dict[str, Any]] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        q = " ".join(sql.split()).lower()

        if "from usuarios u join empresas e on e.id = u.empresa_id" in q and "u.password_hash" in q:
            ident_email, ident_user, nit = params
            emp_by_id = {
                e["id"]: e for e in self._db.empresas if e.get("deleted_at") is None
            }
            matches = []
            for u in self._db.usuarios:
                if u.get("deleted_at") is not None:
                    continue
                emp = emp_by_id.get(u["empresa_id"])
                if not emp or emp["identificador_fiscal"] != nit:
                    continue
                if u["email"].lower() == ident_email or u["nombre_usuario"].lower() == ident_user:
                    matches.append(dict(u))
            self._rows = matches[:2]

        elif "from usuarios u where u.deleted_at is null" in q and "u.password_hash" in q:
            ident_email, ident_user = params
            matches = [
                dict(u)
                for u in self._db.usuarios
                if u.get("deleted_at") is None
                and (u["email"].lower() == ident_email or u["nombre_usuario"].lower() == ident_user)
            ]
            self._rows = matches[:2]

        elif "select activo from empresas where id = %s" in q:
            (empresa_id,) = params
            self._rows = [
                {"activo": e["activo"]}
                for e in self._db.empresas
                if e["id"] == empresa_id and e.get("deleted_at") is None
            ][:1]

        elif "from usuario_roles ur join roles_sistema rs" in q:
            (usuario_id,) = params
            roles_by_id = {r["id"]: r for r in self._db.roles_sistema if r.get("activo", True)}
            matched = []
            for ur in self._db.usuario_roles:
                if ur["usuario_id"] == usuario_id and ur["rol_id"] in roles_by_id:
                    matched.append(roles_by_id[ur["rol_id"]])
            matched.sort(key=lambda r: r["id"])
            self._rows = [{"codigo": r["codigo"]} for r in matched]

        elif "from sucursales s left join usuario_sucursales us" in q:
            usuario_id, empresa_id = params
            us_map = {
                us["sucursal_id"]: us.get("es_principal", False)
                for us in self._db.usuario_sucursales
                if us["usuario_id"] == usuario_id
            }
            sucs = [
                s
                for s in self._db.sucursales
                if s["empresa_id"] == empresa_id
                and s.get("activo", True)
                and s.get("deleted_at") is None
            ]
            sucs.sort(key=lambda s: (not us_map.get(s["id"], False), s["id"]))
            self._rows = [{"id": s["id"]} for s in sucs]

        elif "from usuario_sucursales us join sucursales s" in q:
            (usuario_id,) = params
            active_sucs = {
                s["id"]: s
                for s in self._db.sucursales
                if s.get("activo", True) and s.get("deleted_at") is None
            }
            assigned = [
                us
                for us in self._db.usuario_sucursales
                if us["usuario_id"] == usuario_id and us["sucursal_id"] in active_sucs
            ]
            assigned.sort(key=lambda us: (not us.get("es_principal", False), us["sucursal_id"]))
            self._rows = [{"id": us["sucursal_id"]} for us in assigned]

        elif q.startswith("update usuarios set ultimo_login_at"):
            now, usuario_id = params
            for u in self._db.usuarios:
                if u["id"] == usuario_id:
                    u["ultimo_login_at"] = now
            self._rows = []

        elif "from modulo_empresa me join modulos m" in q:
            (empresa_id,) = params
            mods_by_id = {m["id"]: m for m in self._db.modulos if m.get("activo", True)}
            matched = []
            for me in self._db.modulo_empresa:
                if (
                    me["empresa_id"] == empresa_id
                    and me.get("activo", True)
                    and me["modulo_id"] in mods_by_id
                ):
                    matched.append(mods_by_id[me["modulo_id"]])
            matched.sort(key=lambda m: (m.get("orden", 100), m["id"]))
            self._rows = [{"codigo": m["codigo"]} for m in matched]

        elif "select e.activo as empresa_activa, u.activo as usuario_activo" in q:
            empresa_id, usuario_id = params
            emp = next(
                (
                    e
                    for e in self._db.empresas
                    if e["id"] == empresa_id and e.get("deleted_at") is None
                ),
                None,
            )
            usr = next(
                (
                    u
                    for u in self._db.usuarios
                    if u["id"] == usuario_id
                    and u["empresa_id"] == empresa_id
                    and u.get("deleted_at") is None
                ),
                None,
            )
            if emp and usr:
                self._rows = [{"empresa_activa": emp["activo"], "usuario_activo": usr["activo"]}]
            else:
                self._rows = []

        elif "e.razon_social as empresa_razon_social" in q:
            usuario_id, empresa_id = params
            emp = next(
                (
                    e
                    for e in self._db.empresas
                    if e["id"] == empresa_id and e.get("deleted_at") is None
                ),
                None,
            )
            usr = next(
                (
                    u
                    for u in self._db.usuarios
                    if u["id"] == usuario_id
                    and u["empresa_id"] == empresa_id
                    and u.get("deleted_at") is None
                ),
                None,
            )
            if emp and usr:
                self._rows = [
                    {
                        "key": usr["key"],
                        "nombre_usuario": usr["nombre_usuario"],
                        "nombres": usr["nombres"],
                        "apellidos": usr["apellidos"],
                        "empresa_razon_social": emp["razon_social"],
                        "empresa_identificador_fiscal": emp["identificador_fiscal"],
                    }
                ]
            else:
                self._rows = []
        else:
            raise AssertionError(f"Consulta SQL no soportada en FakeDB: {sql}")

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None


def build_sample_db() -> FakeDB:
    """Crea un dataset representativo con 2 empresas, roles, sucursales y módulos."""
    pw = hash_password("Secreta123!")
    return FakeDB(
        empresas=[
            {
                "id": 1,
                "razon_social": "Tesserak Demo SAS",
                "identificador_fiscal": "900123456-1",
                "activo": True,
                "deleted_at": None,
            },
            {
                "id": 2,
                "razon_social": "Segunda Empresa SAS",
                "identificador_fiscal": "900999888-2",
                "activo": True,
                "deleted_at": None,
            },
        ],
        sucursales=[
            {"id": 10, "empresa_id": 1, "nombre": "Sede Norte", "activo": True, "deleted_at": None},
            {"id": 11, "empresa_id": 1, "nombre": "Sede Sur", "activo": True, "deleted_at": None},
            {"id": 12, "empresa_id": 1, "nombre": "Sede Inactiva", "activo": False, "deleted_at": None},
            {"id": 20, "empresa_id": 2, "nombre": "Sede Principal E2", "activo": True, "deleted_at": None},
        ],
        usuarios=[
            {
                "id": 100,
                "key": "11111111-1111-4111-8111-111111111111",
                "empresa_id": 1,
                "nombre_usuario": "admin",
                "nombres": "Ana",
                "apellidos": "Admin",
                "email": "admin@demo.co",
                "password_hash": pw,
                "activo": True,
                "deleted_at": None,
                "ultimo_login_at": None,
            },
            {
                "id": 101,
                "key": "22222222-2222-4222-8222-222222222222",
                "empresa_id": 1,
                "nombre_usuario": "vendedor",
                "nombres": "Victor",
                "apellidos": "Ventas",
                "email": "duplicado@tesserak.co",
                "password_hash": pw,
                "activo": True,
                "deleted_at": None,
                "ultimo_login_at": None,
            },
            {
                "id": 201,
                "key": "33333333-3333-4333-8333-333333333333",
                "empresa_id": 2,
                "nombre_usuario": "vendedor2",
                "nombres": "Valeria",
                "apellidos": "EmpresaDos",
                "email": "duplicado@tesserak.co",
                "password_hash": pw,
                "activo": True,
                "deleted_at": None,
                "ultimo_login_at": None,
            },
        ],
        roles_sistema=[
            {"id": 1, "codigo": "ADMINISTRADOR", "activo": True},
            {"id": 2, "codigo": "USUARIO", "activo": True},
            {"id": 3, "codigo": "ADMINISTRADOR_SUCURSAL", "activo": True},
            {"id": 4, "codigo": "GESTOR_VENTAS", "activo": True},
            {"id": 5, "codigo": "ASESOR_COMERCIAL", "activo": True},
            {"id": 6, "codigo": "GESTOR_COMPRAS", "activo": True},
        ],
        usuario_roles=[
            {"usuario_id": 100, "rol_id": 1},
            {"usuario_id": 101, "rol_id": 4},
            {"usuario_id": 201, "rol_id": 5},
        ],
        usuario_sucursales=[
            {"usuario_id": 100, "sucursal_id": 11, "empresa_id": 1, "es_principal": True},
            {"usuario_id": 101, "sucursal_id": 10, "empresa_id": 1, "es_principal": True},
            {"usuario_id": 201, "sucursal_id": 20, "empresa_id": 2, "es_principal": True},
        ],
        modulos=[
            {"id": 1, "codigo": "CRM", "orden": 10, "activo": True},
            {"id": 2, "codigo": "VENTAS", "orden": 20, "activo": True},
            {"id": 3, "codigo": "COMPRAS", "orden": 70, "activo": True},
        ],
        modulo_empresa=[
            {"empresa_id": 1, "modulo_id": 1, "activo": True},
            {"empresa_id": 1, "modulo_id": 2, "activo": True},
            {"empresa_id": 1, "modulo_id": 3, "activo": False},
            {"empresa_id": 2, "modulo_id": 1, "activo": True},
        ],
    )
