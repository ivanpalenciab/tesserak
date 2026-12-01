# Tesserak External API

API REST construida con **FastAPI** para habilitar conexiones externas seguras de clientes de Tesserak.

## Características actuales

- **Autenticación por `usuario` + `key` (UUID v4)** contra la tabla `usuarios` de PostgreSQL (`POST /api/v1/auth/token`).
- **Emisión de Access Token JWT (`HS256`)** con contexto multi-empresa (`empresa_id`), sucursales autorizadas (`sucursal_ids`), roles (`roles`) y vigencia configurable.
- **Verificación de token** (`GET /api/v1/auth/me`) protegida con `HTTPBearer`.
- **Healthcheck** (`GET /health`) con validación de conectividad a PostgreSQL.
- **Documentación OpenAPI automática**:
  - Swagger UI: `http://localhost:8000/docs`
  - ReDoc: `http://localhost:8000/redoc`
  - Esquema OpenAPI JSON: `http://localhost:8000/openapi.json`

## Configuración local

1. Crear entorno virtual e instalar dependencias:

```powershell
cd external_api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

2. Configurar variables de entorno copiando `.env.example` a `.env`:

```powershell
Copy-Item .env.example .env
```

3. Levantar el servidor de desarrollo:

```powershell
uvicorn main:app --reload --port 8000
```

4. Abrir la documentación interactiva en `http://localhost:8000/docs`.

## Flujo de uso

1. Solicitar token en `POST /api/v1/auth/token`:

```json
{
  "usuario": "admin.acme",
  "key": "550e8400-e29b-41d4-a716-446655440000"
}
```

2. Enviar el token en las siguientes peticiones:

```http
Authorization: Bearer <access_token>
```

3. Verificar sesión en `GET /api/v1/auth/me`.

## Pruebas automatizadas

```powershell
pytest -v
```
