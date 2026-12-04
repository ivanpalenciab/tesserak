from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from config.db import get_db
from config.settings import Settings, get_settings
from schemas.auth import (
    PermisosEfectivosResponse,
    TokenClaimsResponse,
    TokenRequest,
    TokenResponse,
)
from schemas.errors import ErrorResponse
from services.auth_service import authenticate_with_key
from services.authorization import build_effective_permissions, get_current_user

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["Autenticación"],
)


@router.post(
    "/token",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Generar Access Token JWT",
    description=(
        "Autentica una integración externa utilizando el **usuario** (`nombre_usuario` o `email`) "
        "y la **key** (`UUID v4`) asignada al usuario en la base de datos de Tesserak.\n\n"
        "### Cómo usar el token obtenido\n"
        "1. Copia el valor del campo `access_token` de la respuesta.\n"
        "2. En Swagger UI haz clic en el botón **Authorize** (arriba a la derecha) y pega el token.\n"
        "3. En tus integraciones HTTP envía la cabecera:\n"
        "   ```http\n"
        "   Authorization: Bearer <access_token>\n"
        "   ```\n\n"
        "### Validaciones aplicadas\n"
        "- El par `(usuario, key)` debe coincidir con un registro activo y no eliminado en `usuarios`.\n"
        "- La empresa asociada al usuario debe estar activa y no eliminada en `empresas`.\n"
        "- El token emitido hereda automáticamente el `empresa_id`, las `sucursal_ids` autorizadas y los `roles` del usuario."
    ),
    responses={
        status.HTTP_200_OK: {
            "description": "Autenticación exitosa. Retorna el `access_token` JWT y el contexto del usuario.",
            "model": TokenResponse,
        },
        status.HTTP_401_UNAUTHORIZED: {
            "description": "El usuario o la key no coinciden o el registro fue eliminado.",
            "model": ErrorResponse,
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "credenciales_invalidas",
                            "message": "El usuario o la key proporcionados no son válidos.",
                            "details": [],
                        }
                    }
                }
            },
        },
        status.HTTP_403_FORBIDDEN: {
            "description": "El usuario o su empresa se encuentran inactivos o suspendidos.",
            "model": ErrorResponse,
            "content": {
                "application/json": {
                    "examples": {
                        "usuario_inactivo": {
                            "summary": "Usuario inactivo",
                            "value": {
                                "error": {
                                    "code": "usuario_inactivo",
                                    "message": "El usuario se encuentra inactivo. Comunícate con el administrador de tu empresa.",
                                    "details": [],
                                }
                            },
                        },
                        "empresa_inactiva": {
                            "summary": "Empresa inactiva",
                            "value": {
                                "error": {
                                    "code": "empresa_inactiva",
                                    "message": "La empresa asociada al usuario se encuentra suspendida o inactiva.",
                                    "details": [],
                                }
                            },
                        },
                    }
                }
            },
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Error de validación en el cuerpo de la petición (por ejemplo, `key` no es un UUID válido).",
            "model": ErrorResponse,
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "validacion",
                            "message": "Los datos enviados contienen errores de validación.",
                            "details": [
                                {
                                    "field": "body.key",
                                    "message": "Input should be a valid UUID, invalid length: expected length 32 for simple format, found 12",
                                }
                            ],
                        }
                    }
                }
            },
        },
    },
)
def issue_access_token(
    payload: TokenRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Intercambia `usuario` + `key` por un Access Token JWT firmado con HS256."""
    return authenticate_with_key(db=db, payload=payload, settings=settings)


@router.get(
    "/me",
    response_model=TokenClaimsResponse,
    status_code=status.HTTP_200_OK,
    summary="Verificar token y consultar contexto autenticado",
    description=(
        "Valida el **Access Token JWT** enviado en la cabecera `Authorization: Bearer <access_token>` "
        "y devuelve la identidad del usuario, la empresa (`empresa_id`), las sucursales autorizadas, "
        "los roles y la vigencia exacta del token.\n\n"
        "Es útil como prueba rápida de conectividad y autenticación antes de invocar otros recursos."
    ),
    responses={
        status.HTTP_200_OK: {
            "description": "Token válido. Retorna los claims activos del token.",
            "model": TokenClaimsResponse,
        },
        status.HTTP_401_UNAUTHORIZED: {
            "description": "Falta el token, su firma es inválida o el token ya expiró.",
            "model": ErrorResponse,
            "content": {
                "application/json": {
                    "examples": {
                        "token_requerido": {
                            "summary": "Sin cabecera Authorization",
                            "value": {
                                "error": {
                                    "code": "token_requerido",
                                    "message": "Se requiere un encabezado Authorization con formato 'Bearer <access_token>'.",
                                    "details": [],
                                }
                            },
                        },
                        "token_expirado": {
                            "summary": "Token expirado",
                            "value": {
                                "error": {
                                    "code": "token_expirado",
                                    "message": "El access token ha expirado. Solicita uno nuevo en POST /api/v1/auth/token.",
                                    "details": [],
                                }
                            },
                        },
                    }
                }
            },
        },
        status.HTTP_403_FORBIDDEN: {
            "description": "La empresa o el usuario fueron suspendidos o eliminados tras emitir el token.",
            "model": ErrorResponse,
            "content": {
                "application/json": {
                    "examples": {
                        "usuario_inactivo": {
                            "summary": "Usuario inactivo",
                            "value": {
                                "error": {
                                    "code": "usuario_inactivo",
                                    "message": "El usuario se encuentra inactivo. Comunícate con el administrador de tu empresa.",
                                    "details": [],
                                }
                            },
                        },
                        "empresa_inactiva": {
                            "summary": "Empresa inactiva",
                            "value": {
                                "error": {
                                    "code": "empresa_inactiva",
                                    "message": "La empresa asociada al usuario se encuentra suspendida o inactiva.",
                                    "details": [],
                                }
                            },
                        },
                    }
                }
            },
        },
    },
)
def get_authenticated_context(
    claims: TokenClaimsResponse = Depends(get_current_user),
) -> TokenClaimsResponse:
    """Devuelve los claims verificados del token Bearer actual validando sesión activa."""
    return claims


@router.get(
    "/permissions",
    response_model=PermisosEfectivosResponse,
    status_code=status.HTTP_200_OK,
    summary="Consultar matriz de autorización y permisos efectivos",
    description=(
        "Evalúa en tiempo real las reglas de autorización de Tesserak para el token Bearer activo "
        "y devuelve los roles asignados, los módulos activos de la empresa, el alcance de sucursales "
        "y la matriz completa de permisos efectivos por módulo."
    ),
    responses={
        status.HTTP_200_OK: {
            "description": "Matriz de permisos efectivos calculada para el usuario autenticado.",
            "model": PermisosEfectivosResponse,
        },
        status.HTTP_401_UNAUTHORIZED: {
            "description": "Falta el token, su firma es inválida o el token ya expiró.",
            "model": ErrorResponse,
        },
        status.HTTP_403_FORBIDDEN: {
            "description": "La empresa o el usuario se encuentran inactivos o suspendidos.",
            "model": ErrorResponse,
        },
    },
)
def get_effective_permissions(
    claims: TokenClaimsResponse = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PermisosEfectivosResponse:
    """Devuelve la matriz de permisos efectivos del usuario autenticado."""
    return build_effective_permissions(claims=claims, db=db)
