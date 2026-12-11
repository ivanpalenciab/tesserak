# Tesserak MCP Server (Python)

Servidor **Model Context Protocol (MCP)** de Tesserak implementado en Python, con autenticación, autorización RBAC, aislamiento por sucursal y lógica de negocio **100% compatibles** con el backend Go (`backend/internal/*`).

## Modo solo lectura por defecto (`MCP_ENABLE_WRITE_TOOLS`)

Todos los módulos implementan el **CRUD completo** (lectura y escritura), pero por seguridad el servidor arranca inicialmente en **modo solo lectura** (`MCP_ENABLE_WRITE_TOOLS=false`):

- **Modo por defecto (`MCP_ENABLE_WRITE_TOOLS=false`)**: expone únicamente herramientas de consulta (`*_listar`, `*_obtener`, `crm_resumen`) y de sesión (`auth_login`, `auth_whoami`, `auth_logout`). Ninguna herramienta de creación, edición o eliminación se registra ante el cliente MCP.
- **Modo lectura + escritura**: activa `MCP_ENABLE_WRITE_TOOLS=true` en `MCP/.env` o pasa la bandera `--enable-write-tools` al iniciar el servidor.

## Reglas de autenticación implementadas (paridad con el backend Go)

- **Conexión directa a PostgreSQL**: consulta las mismas tablas (`usuarios`, `empresas`, `sucursales`, `usuario_sucursales`, `roles_sistema`, `usuario_roles`, `modulos`, `modulo_empresa`).
- **Login (`POST /auth/login`, `POST /api/v1/auth/login` y tool `auth_login`)**:
  - Acepta `identificador` (correo electrónico o `nombre_usuario`, sin distinción de mayúsculas) o `email` por retrocompatibilidad.
  - Desambiguación multi-empresa con `identificador_fiscal` (`409 empresa_requerida` si el usuario existe en varias empresas).
  - Verificación de contraseñas con **bcrypt** (compatible con los hashes `$2a$10$...` generados por Go).
  - Rechaza usuarios inactivos (`403 usuario_inactivo`) y empresas inactivas/eliminadas (`403 empresa_inactiva`).
  - Resuelve roles de sistema activos y sucursales autorizadas (`ADMINISTRADOR` accede a todas las sucursales activas de su empresa; el resto solo a sus `usuario_sucursales` activas, con fail-closed `[-1]` si no tiene ninguna).
  - Emite JWT **HS256** (TTL de 12 horas) interoperable byte a byte con el backend Go compartiendo `JWT_SECRET`.
- **Validación en tiempo real por petición/invocación**: verifica firma HS256, expiración y confirma en PostgreSQL que empresa y usuario sigan activos.
- **Transportes soportados**:
  - **Streamable HTTP** (`http://<host>:<port>/mcp`): middleware ASGI `Authorization: Bearer <jwt>` + CORS + `/health` y `/auth/login`.
  - **stdio**: token precargado por `MCP_ACCESS_TOKEN` o inicio de sesión en caliente con `auth_login`.

## Instalación y ejecución local

```powershell
cd MCP
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
Copy-Item .env.example .env
```

Configura `DATABASE_URL` y `JWT_SECRET` en `MCP/.env` con los mismos valores que `backend/.env` (si `MCP/.env` no existe, el servidor también intenta cargar `backend/.env`).

### Modo Streamable HTTP (solo lectura por defecto)

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python -m tesserak_mcp --transport streamable-http --port 8090
```

Para habilitar también escritura:

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python -m tesserak_mcp --transport streamable-http --port 8090 --enable-write-tools
```

### Modo stdio (clientes MCP locales)

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python -m tesserak_mcp --transport stdio
```

## Herramientas MCP incluidas

### Autenticación (siempre activas)

| Tool | Descripción |
|---|---|
| `auth_login` | Inicia sesión aplicando las mismas reglas del backend y devuelve JWT + usuario/roles/sucursales/módulos. En `stdio` persiste la sesión local. |
| `auth_whoami` | Devuelve el usuario autenticado, empresa, sucursales autorizadas, matriz completa de permisos RBAC y módulos activos. |
| `auth_logout` | Limpia la sesión local en modo `stdio`. |

### Ventas y Entregas

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `ventas_listar`, `ventas_obtener`, `ventas_entregas_listar`, `ventas_entregas_obtener`, `ventas_metodos_pago_listar` | `can_access_ventas` + aislamiento por sucursal |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `ventas_crear`, `ventas_actualizar`, `ventas_eliminar`, `ventas_entregas_crear`, `ventas_entregas_actualizar`, `ventas_entregas_cambiar_estado` | `can_access_ventas` (`can_delete_ventas` para eliminar) + aislamiento por sucursal |

### CRM (Leads, Oportunidades, Cotizaciones y Campañas)

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `crm_resumen`, `crm_catalogos_listar`, `crm_leads_listar`, `crm_leads_obtener`, `crm_actividades_listar`, `crm_lead_intereses_listar`, `crm_oportunidades_listar`, `crm_oportunidades_obtener`, `crm_oportunidad_items_listar`, `crm_cotizaciones_listar`, `crm_cotizaciones_obtener`, `crm_campanas_listar`, `crm_campanas_obtener`, `crm_campanas_leads_listar`, `crm_campanas_gastos_listar` | `can_access_crm` + aislamiento por sucursal |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `crm_catalogos_gestionar`, `crm_leads_crear`, `crm_leads_actualizar`, `crm_leads_cambiar_estado`, `crm_leads_convertir`, `crm_leads_eliminar`, `crm_actividades_crear`, `crm_actividades_actualizar`, `crm_actividades_eliminar`, `crm_lead_intereses_gestionar`, `crm_oportunidades_crear`, `crm_oportunidades_actualizar`, `crm_oportunidades_cambiar_estado`, `crm_oportunidades_eliminar`, `crm_oportunidad_items_gestionar`, `crm_cotizaciones_crear`, `crm_cotizaciones_cambiar_estado`, `crm_cotizaciones_nueva_version`, `crm_oportunidades_convertir_venta`, `crm_campanas_crear`, `crm_campanas_actualizar`, `crm_campanas_cambiar_estado`, `crm_campanas_leads_gestionar`, `crm_campanas_gastos_gestionar` | `can_access_crm` + aislamiento por sucursal |

### Terceros y Roles de Tercero

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `terceros_listar`, `terceros_obtener`, `terceros_roles_listar`, `terceros_roles_obtener` | Cualquier usuario autenticado |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `terceros_crear`, `terceros_actualizar`, `terceros_eliminar`, `terceros_roles_gestionar` | `can_manage_terceros_cliente` (`GESTOR_VENTAS` restringido a rol `CLIENTE`); `can_manage_terceros_full` para eliminar terceros y gestionar roles |

### Productos, Servicios y Catálogos

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `productos_listar`, `productos_obtener`, `productos_catalogos_listar` | Cualquier usuario autenticado |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `productos_crear`, `productos_actualizar`, `productos_eliminar`, `productos_catalogos_gestionar` | `can_manage_operacion` |

### Listas de Precios y Detalles

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `precios_listas_listar`, `precios_listas_obtener`, `precios_detalles_listar`, `precios_detalles_obtener` | Cualquier usuario autenticado |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `precios_listas_crear`, `precios_listas_actualizar`, `precios_listas_eliminar`, `precios_detalles_crear`, `precios_detalles_actualizar`, `precios_detalles_eliminar` | `can_manage_operacion` |

### Inventario (Sucursales, Ubicaciones, Stock y Kardex)

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `inventario_sucursales_listar`, `inventario_tipos_movimiento_listar`, `inventario_ubicaciones_listar`, `inventario_ubicaciones_obtener`, `inventario_stock_listar`, `inventario_movimientos_listar`, `inventario_movimientos_obtener` | Cualquier usuario autenticado + aislamiento por sucursal |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `inventario_ubicaciones_crear`, `inventario_ubicaciones_actualizar`, `inventario_ubicaciones_eliminar`, `inventario_movimientos_crear` | `can_manage_operacion` + aislamiento por sucursal |

### Compras

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `compras_listar`, `compras_obtener` | `can_access_compras` + aislamiento por sucursal |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `compras_crear`, `compras_actualizar`, `compras_eliminar` | `can_access_compras` (`can_delete_compras` para eliminar; bloqueado para `GESTOR_COMPRAS`) + aislamiento por sucursal; entrada automática idempotente `ENTRADA_COMPRA` a inventario |

### Lealtad (Programas, Reglas, Miembros, Cuentas, Puntos y Conciliación)

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `lealtad_monedas_listar`, `lealtad_programas_listar`, `lealtad_programas_obtener`, `lealtad_programas_empresas_listar`, `lealtad_reglas_listar`, `lealtad_conciliacion_obtener` | `ADMINISTRADOR` (planes `GLOBAL` restringidos al admin global para gestión) |
| **Lectura Ventas** (activas) | `lealtad_programas_operacion_listar`, `lealtad_cuenta_cliente_consultar` | `can_access_ventas` |
| **Lectura Operación** (activas) | `lealtad_paises_listar`, `lealtad_clientes_disponibles_listar`, `lealtad_miembros_buscar`, `lealtad_cuentas_listar`, `lealtad_cuentas_transacciones_listar` | `can_manage_operacion` |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `lealtad_programas_crear`, `lealtad_programas_actualizar`, `lealtad_programas_eliminar`, `lealtad_programas_adhesion_gestionar`, `lealtad_reglas_crear`, `lealtad_reglas_actualizar`, `lealtad_reglas_eliminar`, `lealtad_vencimientos_procesar` (`ADMINISTRADOR`); `lealtad_miembros_registrar`, `lealtad_miembros_inscribir_desde_tercero`, `lealtad_miembros_actualizar`, `lealtad_cuentas_abrir`, `lealtad_cuentas_actualizar_estado`, `lealtad_cuentas_acumular`, `lealtad_cuentas_redimir` (`can_manage_operacion`) | Mismas reglas de adhesión, saldo y vencimientos que el backend Go |

### Empresas, Sucursales y Métodos de Pago

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `empresa_obtener`, `empresa_sucursales_listar`, `empresa_metodos_pago_listar` | Cualquier usuario autenticado (`empresa_sucursales_listar` acotado por sucursal si no es `ADMINISTRADOR`) |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `empresa_actualizar`, `empresa_sucursales_crear`, `empresa_sucursales_actualizar`, `empresa_sucursales_eliminar`, `empresa_metodos_pago_crear`, `empresa_metodos_pago_actualizar`, `empresa_metodos_pago_eliminar` | `ADMINISTRADOR` (crea `BOD-<id>` automático al crear sucursal; protege última sucursal y método de pago `es_defecto`) |

### Usuarios, Roles de Sistema y Perfil

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `usuarios_roles_listar`, `usuarios_sucursales_listar`, `usuarios_mi_perfil_obtener`, `usuarios_listar`, `usuarios_obtener` | Cualquier usuario autenticado (con aislamiento por empresa/sucursal y exclusión de rol `ADMINISTRADOR` para no-admins) |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `usuarios_mi_perfil_actualizar` (usuario propio con verificación bcrypt de `password_actual`), `usuarios_regenerar_key` (propio o `ADMINISTRADOR`), `usuarios_crear`, `usuarios_actualizar`, `usuarios_eliminar` | `ADMINISTRADOR` o `ADMINISTRADOR_SUCURSAL` (acotado a sus sucursales y sin poder gestionar ni asignar el rol `ADMINISTRADOR`) |

### Consecutivos (Tipos de Documento y Secuencias)

| Modo | Tools | Permiso requerido |
|---|---|---|
| **Lectura** (activas) | `consecutivos_tipos_listar`, `consecutivos_secuencias_listar` (con `vista_previa` formateada) | `ADMINISTRADOR` |
| **Escritura** (`MCP_ENABLE_WRITE_TOOLS=true`) | `consecutivos_tipos_crear`, `consecutivos_secuencias_crear`, `consecutivos_secuencias_actualizar` | `ADMINISTRADOR` |

## Pruebas

```powershell
cd MCP
.\.venv\Scripts\pytest -v
```
