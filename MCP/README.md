# Tesserak MCP Server (Python)

Servidor **Model Context Protocol (MCP)** de Tesserak implementado en Python, con autenticación y autorización **100% compatibles** con las reglas del backend Go (`backend/internal/auth`).

## Reglas de autenticación implementadas (paridad con el backend Go)

- **Conexión directa a PostgreSQL**: consulta las mismas tablas (`usuarios`, `empresas`, `sucursales`, `usuario_sucursales`, `roles_sistema`, `usuario_roles`, `modulos`, `modulo_empresa`).
- **Login (`POST /auth/login`, `POST /api/v1/auth/login` y tool `auth_login`)**:
  - Acepta `identificador` (correo electrónico o `nombre_usuario`, sin distinción de mayúsculas) o `email` por retrocompatibilidad.
  - Desambiguación multi-empresa con `identificador_fiscal` (devuelve `409 empresa_requerida` si el usuario existe en varias empresas).
  - Verificación de contraseñas con **bcrypt** (compatible con los hashes `$2a$10$...` generados por Go).
  - Rechaza usuarios inactivos (`403 usuario_inactivo`) y empresas inactivas/eliminadas (`403 empresa_inactiva`).
  - Resuelve roles de sistema activos y sucursales autorizadas (`ADMINISTRADOR` accede a todas las sucursales activas de su empresa; el resto solo a sus `usuario_sucursales` activas, con fail-closed `[-1]` si no tiene ninguna).
  - Actualiza `usuarios.ultimo_login_at` y consulta `modulos_activos` contratados en `modulo_empresa`.
  - Emite JWT **HS256** (TTL de 12 horas) interoperable byte a byte con el backend Go compartiendo `JWT_SECRET`.
- **Validación en tiempo real por petición/invocación**:
  - Verifica firma HS256, expiración y valida en PostgreSQL que tanto la empresa como el usuario sigan activos; si cualquiera se suspende, la sesión queda revocada inmediatamente.
- **Transportes soportados**:
  - **Streamable HTTP** (`http://<host>:<port>/mcp`): protegido por middleware ASGI `Authorization: Bearer <jwt>` + CORS + endpoints `/health` y `/auth/login`.
  - **stdio**: soporta token precargado por `MCP_ACCESS_TOKEN` o inicio de sesión en caliente con la tool `auth_login` (revalidado en cada llamada).

## Instalación y ejecución local

```powershell
cd MCP
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env
```

Asegúrate de configurar `DATABASE_URL` y `JWT_SECRET` en `MCP/.env` con los mismos valores que `backend/.env` (si `MCP/.env` no existe, el servidor también intenta cargar `backend/.env`).

### Modo Streamable HTTP (por defecto)

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python -m tesserak_mcp --transport streamable-http --port 8090
```

Endpoints disponibles:
- `GET /health`
- `POST /auth/login` (y alias `POST /api/v1/auth/login`)
- `POST|GET|DELETE /mcp` (requiere header `Authorization: Bearer <jwt>`)

### Modo stdio (clientes MCP locales)

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python -m tesserak_mcp --transport stdio
```

Opcionalmente define `MCP_ACCESS_TOKEN=<jwt>` antes de iniciar el proceso, o llama a la tool `auth_login`.

## Herramientas MCP incluidas

### Autenticación

| Tool | Descripción |
|---|---|
| `auth_login` | Inicia sesión aplicando las mismas reglas del backend y devuelve el JWT + usuario/roles/sucursales/módulos. En `stdio` persiste la sesión local. |
| `auth_whoami` | Devuelve el usuario autenticado, empresa, sucursales autorizadas, matriz completa de permisos RBAC y módulos activos. |
| `auth_logout` | Limpia la sesión local en modo `stdio`. |

### Ventas y Entregas

| Tool | Permiso requerido | Descripción |
|---|---|---|
| `ventas_listar` | `can_access_ventas` | Lista ventas con paginación y filtros, acotado por empresa y sucursales autorizadas. |
| `ventas_obtener` | `can_access_ventas` | Obtiene una venta por ID con cabecera, cliente, método de pago y líneas de detalle. |
| `ventas_crear` | `can_access_ventas` | Crea una venta transaccional con IVA automático, consecutivo automático, Consumidor Final/Efectivo por defecto, entrega inicial, salida de inventario `SALIDA_VENTA` y redención/acumulación de lealtad. |
| `ventas_actualizar` | `can_access_ventas` | Actualiza campos o detalles de una venta; ejecuta salida de inventario idempotente o reverso de lealtad si se anula. |
| `ventas_eliminar` | `can_delete_ventas` | Soft delete de una venta con reverso idempotente de lealtad (bloqueado para `GESTOR_VENTAS`). |
| `ventas_entregas_listar` | `can_access_ventas` | Lista entregas de ventas con resumen de conteo por estado. |
| `ventas_entregas_obtener` | `can_access_ventas` | Obtiene detalle de una entrega con artículos de la venta e historial de estados. |
| `ventas_entregas_crear` | `can_access_ventas` | Crea un registro de entrega manual para una venta existente. |
| `ventas_entregas_actualizar` | `can_access_ventas` | Actualiza datos logísticos (dirección, receptor, transportadora, guía, fecha estimada). |
| `ventas_entregas_cambiar_estado` | `can_access_ventas` | Transiciona estado de entrega, marca `fecha_entrega_real` en `ENTREGADO` y guarda historial inmutable. |
| `ventas_metodos_pago_listar` | `can_access_ventas` | Lista los métodos de pago de la empresa autenticada. |

## Pruebas

```powershell
cd MCP
.\.venv\Scripts\pytest -v
```
