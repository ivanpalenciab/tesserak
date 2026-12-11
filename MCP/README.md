# Tesserak MCP Server (Python)

Servidor **Model Context Protocol (MCP)** de Tesserak implementado en Python (`mcp` SDK + `psycopg3` + `Starlette`/`Uvicorn`), con **paridad funcional y de seguridad 100%** frente al backend Go (`backend/internal/*`) para todos los **12 módulos de empresa**:

`Auth` · `Ventas y Entregas` · `CRM` · `Terceros` · `Productos` · `Precios` · `Inventario` · `Compras` · `Lealtad` · `Empresas` · `Usuarios` · `Consecutivos`

---

## 1. Arquitectura

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                    Clientes MCP (IA / IDE / Agentes)                    │
│   • Streamable HTTP: Authorization: Bearer <jwt> → POST /mcp            │
│   • stdio local:     MCP_ACCESS_TOKEN o tool auth_login                 │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼─────────────────────────────────────┐
│                   Tesserak MCP Server (Python 3.12+)                    │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │ Capa de Transporte y Auth (server.py + auth/*)                    │  │
│  │  • GET /health · POST /auth/login · POST /api/v1/auth/login       │  │
│  │  • BearerAuthCORSMiddleware (HS256 + verificación activa en BD)   │  │
│  │  • RBAC multi-rol aditivo + aislamiento por empresa y sucursales  │  │
│  │  • Toggle global MCP_ENABLE_WRITE_TOOLS=false (solo lectura def.) │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │ 12 Módulos de Dominio (servicios transaccionales + tools MCP)     │  │
│  │  ventas · crm · terceros · productos · precios · inventario       │  │
│  │  compras · lealtad · empresas · usuarios · consecutivos · auth    │  │
│  └───────────────────────────────────────────────────────────────────┘  │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ psycopg[binary,pool]
┌───────────────────────────────────▼─────────────────────────────────────┐
│                       PostgreSQL (misma BD que Go)                      │
│  Comparte DATABASE_URL y JWT_SECRET con backend/ (JWT interoperable)    │
└─────────────────────────────────────────────────────────────────────────┘
```

### Decisiones de diseño clave
- **Acceso directo a PostgreSQL**: se conecta al mismo esquema y pool de tablas que el backend Go (sin pasar por llamadas HTTP intermedias).
- **Interoperabilidad JWT byte a byte**: comparte `JWT_SECRET` (HS256, TTL 12 h) con el backend Go; un token emitido por `POST /api/v1/auth/login` en Go es válido en el servidor MCP y viceversa.
- **Alcance de cuentas**: exclusivo para usuarios de empresa (`usuarios`, `empresas`, `sucursales`, `roles_sistema`); las cuentas del Backoffice de plataforma no son aceptadas.
- **Validación en tiempo real**: en cada petición/invocación se verifica firma HS256, expiración y estado activo en PostgreSQL tanto del usuario como de su empresa (revocación inmediata ante suspensión).
- **Modo solo lectura por defecto (`MCP_ENABLE_WRITE_TOOLS=false`)**: todos los CRUD completos están implementados, pero al arrancar solo se exponen las herramientas de **lectura y autenticación**. Activar escritura requiere `MCP_ENABLE_WRITE_TOOLS=true` o la bandera `--enable-write-tools`.

---

## 2. Seguridad, RBAC y Aislamiento Multi-tenant

### Reglas de login
- Acepta `identificador` (correo o `nombre_usuario`, case-insensitive) o `email` por retrocompatibilidad.
- Desambiguación multi-empresa con `identificador_fiscal` (`409 empresa_requerida` si el usuario existe en más de una empresa).
- Contraseñas verificadas con **bcrypt** (compatible con los hashes `$2a$10$...` de Go).
- Rechaza cuentas inactivas (`403 usuario_inactivo`) y empresas suspendidas/eliminadas (`403 empresa_inactiva`).

### Roles de sistema (RBAC multi-rol aditivo) y aislamiento por sucursal
Los permisos de los roles asignados en `usuario_roles` se **suman** (unión aditiva) y los datos operativos se filtran por las sucursales activas del usuario en `usuario_sucursales` (fail-closed `[-1]` si no tiene sucursales asignadas):

| Rol (`codigo`) | Alcance efectivo |
|---|---|
| `ADMINISTRADOR` | Acceso total a su empresa, todas las sucursales activas, Empresas/Sucursales/Métodos de pago, Consecutivos, Planes de Lealtad y Usuarios. |
| `ADMINISTRADOR_SUCURSAL` | Acceso administrativo a operación y gestión de usuarios únicamente dentro de sus sucursales asignadas (no puede gestionar ni asignar rol `ADMINISTRADOR`, ni acceder a Consecutivos o administración de planes de Lealtad). |
| `GESTOR_VENTAS` | Ventas, entregas, consulta de lealtad por cliente y creación/edición de terceros restringida al rol `CLIENTE` (sin eliminar ventas ni terceros). |
| `ASESOR_COMERCIAL` | Acceso exclusivo al módulo CRM (leads, oportunidades, cotizaciones, campañas y catálogos) en sus sucursales. |
| `GESTOR_COMPRAS` | Consulta, creación y edición de compras en sus sucursales (sin eliminar compras). |
| `USUARIO` | Acceso operativo estándar acotado a sus sucursales asignadas. |

---

## 3. Variables de entorno

Plantilla en [`.env.example`](.env.example). Si `MCP/.env` no existe, el servidor intenta cargar `backend/.env` automáticamente.

| Variable | Obligatoria | Por defecto | Descripción |
|---|---|---|---|
| `DATABASE_URL` | Sí | — | Cadena de conexión PostgreSQL (idéntica a `backend/.env`). |
| `JWT_SECRET` | Sí | — | Secreto HS256 compartido con el backend Go. |
| `MCP_TRANSPORT` | No | `streamable-http` | Transporte MCP: `streamable-http` o `stdio`. |
| `MCP_HOST` | No | `0.0.0.0` | Interfaz de escucha en modo HTTP. |
| `MCP_PORT` | No | `8090` | Puerto de escucha en modo HTTP. |
| `MCP_CORS_ORIGIN` | No | `http://localhost:4200,http://localhost:4300` | Orígenes CORS permitidos separados por coma. |
| `MCP_ENABLE_WRITE_TOOLS` | No | `false` | `false` = solo lectura y auth; `true` = habilita también herramientas de escritura (crear/actualizar/eliminar). |
| `MCP_ACCESS_TOKEN` | No | *(vacío)* | Token JWT precargado para modo `stdio` (alternativa a llamar `auth_login`). |
| `DB_POOL_MIN_SIZE` | No | `1` | Conexiones mínimas en el pool `psycopg_pool`. |
| `DB_POOL_MAX_SIZE` | No | `10` | Conexiones máximas en el pool `psycopg_pool`. |

---

## 4. Despliegue con Docker

### 4.1. Con Docker Compose (todo el stack Tesserak)

Desde la raíz del repositorio:

```powershell
# Levantar PostgreSQL, Backend Go, Frontends y Servidor MCP (solo lectura por defecto)
docker compose up -d --build

# Levantar solo PostgreSQL y el Servidor MCP
docker compose up -d --build postgres mcp
```

El servicio `mcp` queda disponible en:
- **Healthcheck:** `http://localhost:8090/health`
- **Login JWT:** `POST http://localhost:8090/auth/login` (alias `POST /api/v1/auth/login`)
- **Endpoint MCP Streamable HTTP:** `http://localhost:8090/mcp`

Para habilitar herramientas de escritura en Docker Compose:

```powershell
$env:MCP_ENABLE_WRITE_TOOLS = "true"
docker compose up -d mcp
```

### 4.2. Build y ejecución standalone del Dockerfile

```powershell
# Construir imagen multi-stage liviana (usuario no-root tesserak)
docker build -t tesserak-mcp:latest ./MCP

# Ejecutar en modo Streamable HTTP (solo lectura por defecto)
docker run -d --name tesserak-mcp `
  -p 8090:8090 `
  -e DATABASE_URL="postgres://tesserak:tesserak@host.docker.internal:5432/tesserak?sslmode=disable" `
  -e JWT_SECRET="tesserak-dev-secret-cambiar-en-produccion" `
  -e MCP_ENABLE_WRITE_TOOLS="false" `
  tesserak-mcp:latest
```

Para ejecutar el contenedor en modo `stdio` (por ejemplo desde un cliente MCP local):

```powershell
docker run --rm -i `
  -e DATABASE_URL="postgres://tesserak:tesserak@host.docker.internal:5432/tesserak?sslmode=disable" `
  -e JWT_SECRET="tesserak-dev-secret-cambiar-en-produccion" `
  -e MCP_ACCESS_TOKEN="<tu_jwt>" `
  tesserak-mcp:latest --transport stdio
```

---

## 5. Ejecución local (sin Docker)

Requisitos: **Python 3.11+**.

```powershell
cd MCP
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env
```

Edita `MCP/.env` con los mismos `DATABASE_URL` y `JWT_SECRET` de `backend/.env`.

```powershell
# Modo Streamable HTTP (solo lectura por defecto)
$env:PYTHONPATH = "src"
.\.venv\Scripts\python -m tesserak_mcp --transport streamable-http --port 8090

# Modo Streamable HTTP habilitando también escritura
.\.venv\Scripts\python -m tesserak_mcp --transport streamable-http --port 8090 --enable-write-tools

# Modo stdio (logs enviados automáticamente a stderr)
.\.venv\Scripts\python -m tesserak_mcp --transport stdio
```

---

## 6. Conexión desde clientes MCP

### 6.1. Streamable HTTP (`/mcp`)

1. Obtén un JWT (desde el MCP o desde el backend Go):
   ```powershell
   $login = Invoke-RestMethod -Method Post -Uri "http://localhost:8090/auth/login" `
     -ContentType "application/json" `
     -Body '{"identificador":"admin","password":"Secreta123!"}'
   $token = $login.access_token
   ```
2. Invoca `tools/list` o `tools/call` enviando `Authorization: Bearer <token>`:
   ```powershell
   Invoke-RestMethod -Method Post -Uri "http://localhost:8090/mcp" `
     -Headers @{
       "Authorization" = "Bearer $token"
       "Accept"        = "application/json, text/event-stream"
     } `
     -ContentType "application/json" `
     -Body '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
   ```
3. Ejemplo de configuración para clientes MCP con soporte Streamable HTTP:
   ```json
   {
     "mcpServers": {
       "tesserak": {
         "url": "http://localhost:8090/mcp",
         "headers": {
           "Authorization": "Bearer <JWT_DE_TESSERAK>"
         }
       }
     }
   }
   ```

### 6.2. Modo `stdio` (Claude Desktop / Cursor / IDEs)

```json
{
  "mcpServers": {
    "tesserak": {
      "command": "C:\\ruta\\al\\repo\\MCP\\.venv\\Scripts\\python.exe",
      "args": ["-m", "tesserak_mcp", "--transport", "stdio"],
      "env": {
        "PYTHONPATH": "C:\\ruta\\al\\repo\\MCP\\src",
        "DATABASE_URL": "postgres://tesserak:tesserak@localhost:5432/tesserak?sslmode=disable",
        "JWT_SECRET": "tesserak-dev-secret-cambiar-en-produccion",
        "MCP_ENABLE_WRITE_TOOLS": "false"
      }
    }
  }
}
```

> Si no defines `MCP_ACCESS_TOKEN`, basta con pedirle al agente que ejecute la tool `auth_login` al iniciar la conversación.

---

## 7. Catálogo completo de herramientas MCP

Por defecto (`MCP_ENABLE_WRITE_TOOLS=false`) se registran **66 herramientas** (3 de autenticación + 63 de lectura). Al activar `MCP_ENABLE_WRITE_TOOLS=true` se habilitan además las **81 herramientas de escritura** (total: **147 herramientas**).

### 7.1. Autenticación (siempre activas)

| Tool | Descripción |
|---|---|
| `auth_login` | Inicia sesión con las reglas exactas del backend y devuelve JWT + usuario, roles, sucursales y módulos activos. En `stdio` persiste el token en memoria. |
| `auth_whoami` | Devuelve el usuario autenticado, empresa, sucursales autorizadas, matriz completa de permisos RBAC y módulos activos. |
| `auth_logout` | Limpia la sesión local en modo `stdio`. |

### 7.2. Ventas y Entregas

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `ventas_listar`, `ventas_obtener`, `ventas_entregas_listar`, `ventas_entregas_obtener`, `ventas_metodos_pago_listar` | `can_access_ventas` + aislamiento por sucursal |
| **Escritura** | `ventas_crear`, `ventas_actualizar`, `ventas_eliminar`, `ventas_entregas_crear`, `ventas_entregas_actualizar`, `ventas_entregas_cambiar_estado` | `can_access_ventas` (`can_delete_ventas` para eliminar; bloqueado para `GESTOR_VENTAS`). IVA automático, consecutivo `VEN`, Consumidor Final/Efectivo por defecto, salida `SALIDA_VENTA`, entrega inicial y redención/acumulación/reverso de lealtad. |

### 7.3. CRM (Leads, Oportunidades, Cotizaciones y Campañas)

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `crm_resumen`, `crm_catalogos_listar`, `crm_leads_listar`, `crm_leads_obtener`, `crm_actividades_listar`, `crm_lead_intereses_listar`, `crm_oportunidades_listar`, `crm_oportunidades_obtener`, `crm_oportunidad_items_listar`, `crm_cotizaciones_listar`, `crm_cotizaciones_obtener`, `crm_campanas_listar`, `crm_campanas_obtener`, `crm_campanas_leads_listar`, `crm_campanas_gastos_listar` | `can_access_crm` + aislamiento por sucursal |
| **Escritura** | `crm_catalogos_gestionar`, `crm_leads_crear`, `crm_leads_actualizar`, `crm_leads_cambiar_estado`, `crm_leads_convertir`, `crm_leads_eliminar`, `crm_actividades_crear`, `crm_actividades_actualizar`, `crm_actividades_eliminar`, `crm_lead_intereses_gestionar`, `crm_oportunidades_crear`, `crm_oportunidades_actualizar`, `crm_oportunidades_cambiar_estado`, `crm_oportunidades_eliminar`, `crm_oportunidad_items_gestionar`, `crm_cotizaciones_crear`, `crm_cotizaciones_cambiar_estado`, `crm_cotizaciones_nueva_version`, `crm_oportunidades_convertir_venta`, `crm_campanas_crear`, `crm_campanas_actualizar`, `crm_campanas_cambiar_estado`, `crm_campanas_leads_gestionar`, `crm_campanas_gastos_gestionar` | `can_access_crm` + sucursal. Incluye sincronización de `valor_estimado`, cotizaciones versionadas `COT`, conversión a venta real y máquina de estados de campañas con atribución `first_touch`. |

### 7.4. Terceros y Roles de Tercero

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `terceros_listar`, `terceros_obtener`, `terceros_roles_listar`, `terceros_roles_obtener` | Cualquier usuario autenticado |
| **Escritura** | `terceros_crear`, `terceros_actualizar`, `terceros_eliminar`, `terceros_roles_gestionar` | `can_manage_terceros_cliente` (`GESTOR_VENTAS` restringido a rol `CLIENTE`); `can_manage_terceros_full` para eliminar terceros y gestionar roles (protege `es_sistema`). |

### 7.5. Productos, Servicios y Catálogos

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `productos_listar`, `productos_obtener`, `productos_catalogos_listar` | Cualquier usuario autenticado |
| **Escritura** | `productos_crear`, `productos_actualizar`, `productos_eliminar`, `productos_catalogos_gestionar` | `can_manage_operacion`. Valida `metodo_valoracion_id` si `control_inventario=true` y `modalidad_id` para servicios. |

### 7.6. Listas de Precios y Detalles

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `precios_listas_listar`, `precios_listas_obtener`, `precios_detalles_listar`, `precios_detalles_obtener` | Cualquier usuario autenticado |
| **Escritura** | `precios_listas_crear`, `precios_listas_actualizar`, `precios_listas_eliminar`, `precios_detalles_crear`, `precios_detalles_actualizar`, `precios_detalles_eliminar` | `can_manage_operacion`. Valida rangos de vigencia y pertenencia del artículo a la empresa. |

### 7.7. Inventario (Sucursales, Ubicaciones, Stock y Kardex)

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `inventario_sucursales_listar`, `inventario_tipos_movimiento_listar`, `inventario_ubicaciones_listar`, `inventario_ubicaciones_obtener`, `inventario_stock_listar`, `inventario_movimientos_listar`, `inventario_movimientos_obtener` | Cualquier usuario autenticado + aislamiento por sucursal |
| **Escritura** | `inventario_ubicaciones_crear`, `inventario_ubicaciones_actualizar`, `inventario_ubicaciones_eliminar`, `inventario_movimientos_crear` | `can_manage_operacion` + sucursal. Soporta `ENTRADA`, `SALIDA` y `TRASLADO` con costo promedio ponderado, `FOR UPDATE` y consecutivos `INV`. |

### 7.8. Compras

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `compras_listar`, `compras_obtener` | `can_access_compras` + aislamiento por sucursal |
| **Escritura** | `compras_crear`, `compras_actualizar`, `compras_eliminar` | `can_access_compras` (`can_delete_compras` para eliminar; bloqueado para `GESTOR_COMPRAS`) + sucursal. Consecutivo `COM` y entrada automática idempotente `ENTRADA_COMPRA` para productos inventariables. |

### 7.9. Lealtad (Programas, Reglas, Miembros, Cuentas, Puntos y Conciliación)

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura — Admin** (activas) | `lealtad_monedas_listar`, `lealtad_programas_listar`, `lealtad_programas_obtener`, `lealtad_programas_empresas_listar`, `lealtad_reglas_listar`, `lealtad_conciliacion_obtener` | `ADMINISTRADOR` (planes `GLOBAL` administrados solo por `ipalenciab`) |
| **Lectura — Ventas** (activas) | `lealtad_programas_operacion_listar`, `lealtad_cuenta_cliente_consultar` | `can_access_ventas` |
| **Lectura — Operación** (activas) | `lealtad_paises_listar`, `lealtad_clientes_disponibles_listar`, `lealtad_miembros_buscar`, `lealtad_cuentas_listar`, `lealtad_cuentas_transacciones_listar` | `can_manage_operacion` |
| **Escritura** | `lealtad_programas_crear`, `lealtad_programas_actualizar`, `lealtad_programas_eliminar`, `lealtad_programas_adhesion_gestionar`, `lealtad_reglas_crear`, `lealtad_reglas_actualizar`, `lealtad_reglas_eliminar`, `lealtad_vencimientos_procesar` (`ADMINISTRADOR`); `lealtad_miembros_registrar`, `lealtad_miembros_inscribir_desde_tercero`, `lealtad_miembros_actualizar`, `lealtad_cuentas_abrir`, `lealtad_cuentas_actualizar_estado`, `lealtad_cuentas_acumular`, `lealtad_cuentas_redimir` (`can_manage_operacion`) | Mismas reglas de adhesión, protección `es_sistema`, motor de reglas, bloqueo `FOR UPDATE` y procesamiento idempotente de vencimientos que el backend Go. |

### 7.10. Empresas, Sucursales y Métodos de Pago

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `empresa_obtener`, `empresa_sucursales_listar`, `empresa_metodos_pago_listar` | Cualquier usuario autenticado (`empresa_sucursales_listar` acotado por sucursal si no es `ADMINISTRADOR`) |
| **Escritura** | `empresa_actualizar`, `empresa_sucursales_crear`, `empresa_sucursales_actualizar`, `empresa_sucursales_eliminar`, `empresa_metodos_pago_crear`, `empresa_metodos_pago_actualizar`, `empresa_metodos_pago_eliminar` | `ADMINISTRADOR`. Crea bodega `BOD-<id>` automática al crear sucursal; protege la última sucursal y el método de pago por defecto (`Efectivo`). |

### 7.11. Usuarios, Roles de Sistema y Perfil

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `usuarios_roles_listar`, `usuarios_sucursales_listar`, `usuarios_mi_perfil_obtener`, `usuarios_listar`, `usuarios_obtener` | Cualquier usuario autenticado (con aislamiento por empresa/sucursal y exclusión de `ADMINISTRADOR` en roles para no-admins) |
| **Escritura** | `usuarios_mi_perfil_actualizar` (usuario propio validando `password_actual`), `usuarios_regenerar_key` (propio o `ADMINISTRADOR`), `usuarios_crear`, `usuarios_actualizar`, `usuarios_eliminar` | `ADMINISTRADOR` o `ADMINISTRADOR_SUCURSAL` (acotado a sus sucursales, sin poder crear/editar/eliminar `ADMINISTRADOR`). |

### 7.12. Consecutivos (Tipos de Documento y Secuencias)

| Modo | Tools | Permiso / Reglas |
|---|---|---|
| **Lectura** (activas) | `consecutivos_tipos_listar`, `consecutivos_secuencias_listar` (incluye `vista_previa` formateada) | `ADMINISTRADOR` |
| **Escritura** | `consecutivos_tipos_crear`, `consecutivos_secuencias_crear`, `consecutivos_secuencias_actualizar` | `ADMINISTRADOR` |

---

## 8. Estructura del paquete `MCP/`

```text
MCP/
├── Dockerfile                # Imagen multi-stage Python 3.12-slim (usuario no-root + healthcheck)
├── .dockerignore             # Exclusiones limpias de build
├── .env.example              # Plantilla de configuración
├── pyproject.toml            # Empaquetado PEP 621 y script CLI tesserak-mcp
├── requirements.txt          # Dependencias runtime y pruebas
├── README.md                 # Esta documentación
├── src/tesserak_mcp/
│   ├── __main__.py           # python -m tesserak_mcp
│   ├── config.py             # Carga de .env y variables de entorno
│   ├── db.py                 # Pool psycopg_pool con dict_row
│   ├── errors.py             # Catálogo uniforme AppError (paridad Go)
│   ├── server.py             # MCPServer, Streamable HTTP, stdio y rutas /health, /auth/login
│   ├── auth/                 # Claims RBAC, JWT HS256 interoperable, login y middleware Bearer+CORS
│   ├── ventas/               # Ventas, entregas y hooks transaccionales (consecutivos, stock, lealtad)
│   ├── crm/                  # Catálogos, leads, oportunidades, cotizaciones y campañas
│   ├── terceros/             # Terceros y roles globales
│   ├── productos/            # Artículos (productos/servicios) y catálogos
│   ├── precios/              # Listas de precios y detalles
│   ├── inventario/           # Sucursales, ubicaciones, stock y Kardex
│   ├── compras/              # Compras y hook idempotente ENTRADA_COMPRA
│   ├── lealtad/              # Planes, adhesiones, reglas, miembros, cuentas, conciliación y vencimientos
│   ├── empresas/             # Empresa propia, sucursales y métodos de pago
│   ├── usuarios/             # Usuarios, roles, sucursales, perfil y key UUID
│   ├── consecutivos/         # Tipos de documento y secuencias
│   └── tools/                # Registro de tools MCP con decorador write_tool controlado por config
└── tests/                    # 61 pruebas automatizadas (unitarias, RBAC, modo solo lectura y HTTP E2E)
```

---

## 9. Pruebas automatizadas

```powershell
cd MCP
.\.venv\Scripts\pytest -v
```

La suite ejecuta **61 pruebas** que cubren:
- Interoperabilidad JWT HS256 byte a byte con tokens generados por el backend Go.
- Reglas de login multi-empresa, bcrypt, usuarios/empresas inactivos y validación en tiempo real.
- Matriz RBAC multi-rol aditiva y aislamiento por sucursal fail-closed.
- Verificación de modo solo lectura por defecto (`MCP_ENABLE_WRITE_TOOLS=false` registra exactamente las 66 tools de lectura/auth y ninguna de escritura).
- CRUD completo, transacciones, rollbacks, hooks de inventario/lealtad y pruebas end-to-end por Streamable HTTP para todos los módulos.
