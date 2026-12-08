# Tesserak External API

API REST construida con **FastAPI** para habilitar conexiones externas seguras de clientes de Tesserak.

## Características actuales

- **Autenticación por `usuario` + `key` (UUID v4)** contra la tabla `usuarios` de PostgreSQL (`POST /api/v1/auth/token`).
- **Emisión de Access Token JWT (`HS256`)** con contexto multi-empresa (`empresa_id`), sucursales autorizadas (`sucursal_ids`), roles (`roles`), banderas de rol, módulos activos (`modulos_activos`) y vigencia configurable.
- **Autorización alineada con la API interna** (`services/authorization.py`):
  - Validación en tiempo real de empresa y usuario activos en cada petición (`get_current_user`).
  - Modelo aditivo de roles (`ADMINISTRADOR`, `ADMINISTRADOR_SUCURSAL`, `GESTOR_VENTAS`, `ASESOR_COMERCIAL`, `GESTOR_COMPRAS`, `USUARIO`) y dependencias reutilizables (`require_admin`, `require_admin_or_branch_admin`, `require_permission`, `require_crm_access`, `require_ventas_access`, `require_compras_access`, `require_operacion_write`, `require_module`, etc.).
  - Aislamiento estricto multi-empresa y por sucursales con política *fail-closed* (`assert_empresa_access`, `assert_sucursal_access`, `resolve_target_sucursal`).
- **Verificación de token** (`GET /api/v1/auth/me`) e **introspección de permisos efectivos** (`GET /api/v1/auth/permissions`) protegidas con `HTTPBearer`.
- **Módulo de Ventas para integraciones propias y e-commerce**:
  - API canónica (`POST/GET/PATCH/DELETE /api/v1/ventas`) con soporte para `articulo_id` o SKU (`articulo_codigo`), resolución/creación automática de clientes o *Consumidor Final*, moneda por ID o código ISO, idempotencia (`referencia_externa` / `Idempotency-Key`), descuento transaccional de inventario (`SALIDA_VENTA`), reingreso automático al anular (`DEVOLUCION_CLIENTE`) e integración atómica de **Lealtad** (redención con `puntos_redimir`, acumulación automática por reglas y reverso al anular/eliminar).
  - Adaptadores nativos listos para **Shopify** (`POST /api/v1/ventas/integraciones/shopify`) y **WooCommerce** (`POST /api/v1/ventas/integraciones/woocommerce`), con verificación opcional de firma HMAC-SHA256 (`X-Shopify-Hmac-Sha256` / `X-WC-Webhook-Signature`) y manejo idempotente de cancelaciones/reembolsos.
- **Módulo de Productos** (`/api/v1/productos`): catálogo CRUD con búsqueda directa por SKU (`GET /api/v1/productos/sku/{codigo}`), catálogos auxiliares (`GET /api/v1/productos/catalogos`), sincronización incremental (`updated_since`) y stock agregado opcional.
- **Módulo de Inventario** (`/api/v1/inventario`): consulta de stock por ubicación o por SKU (`GET /api/v1/inventario/stock/sku/{codigo}`), gestión de bodegas y movimientos transaccionales (`ENTRADA`, `SALIDA`, `TRASLADO`) por ID o SKU.
- **Módulo de Listas de Precios** (`/api/v1/listas-precios`): gestión de listas y detalles por ID o SKU, sincronización incremental (`updated_since`) y consulta de precios vigentes con escalas de volumen e IVA (`GET /api/v1/listas-precios/vigentes/sku/{codigo}`).
- **Módulo de Terceros** (`/api/v1/terceros`): gestión de clientes, proveedores y roles de tercero, búsqueda directa por identificación (`GET /api/v1/terceros/identificacion/{numero}`), filtros por `rol_codigo`/`email`/`updated_since` y restricción `solo_rol_cliente` para `GESTOR_VENTAS`.
- **Auditoría Unificada Híbrida** (`/api/v1/auditoria`): middleware automático que registra en `auditoria_eventos` (`000037`) toda mutación (`POST/PATCH/PUT/DELETE`) y rechazo `401/403` con `X-Request-ID`, sanitización OWASP (`[REDACTED]`), latencia y `origen` (`API_EXTERNA`, `WEBHOOK_SHOPIFY`, `WEBHOOK_WOOCOMMERCE`) en la misma tabla que el backend interno (`PLATAFORMA_WEB`). Consulta exclusiva para `ADMINISTRADOR`.
- **Seguridad perimetral y Rate Limiting** (`services/security_middleware.py`):
  - Límite por ventana deslizante configurable vía `.env` (`RATE_LIMIT_AUTH_PER_MINUTE=15` por IP en `/api/v1/auth/token` y `RATE_LIMIT_API_PER_MINUTE=120` por `empresa_id` en `/api/v1/*`) con cabeceras `X-RateLimit-*`, `Retry-After` y respuesta `429`.
  - Límite de tamaño de payload (`MAX_REQUEST_BODY_BYTES`, respuesta `413`).
  - Cabeceras de seguridad OWASP (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store` en `/api/v1/auth/*` y `Strict-Transport-Security` en producción).
- **Versionado preparado para multi-versión (`/api/v<n>/...`)**:
  - `routes/v1/__init__.py` agrupa `v1_router` (`/api/v1`) dejando el contrato `v1` aislado para poder montar `routes/v2/` (`/api/v2`) sin romper integraciones existentes.
  - Los middlewares de seguridad, rate limiting y auditoría detectan dinámicamente cualquier `/api/v<n>/`, emiten la cabecera `X-API-Version` (con soporte RFC 8594 `Deprecation`/`Sunset`), registran `api_version` en `auditoria_eventos` y exponen `GET /api/versions`.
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

## Despliegue con Docker Compose

Desde la raíz del monorepo, el servicio `external-api` queda orquestado junto con `postgres` y `backend`:

```powershell
docker compose up -d --build external-api
```

Variables recomendadas para producción:
- `EXTERNAL_API_JWT_SECRET`: clave aleatoria segura (mín. 32 caracteres).
- `EXTERNAL_API_CORS_ORIGINS`: orígenes permitidos separados por coma.
- `SHOPIFY_WEBHOOK_SECRET` / `WOOCOMMERCE_WEBHOOK_SECRET`: secretos para validar firmas HMAC-SHA256 en webhooks directos.

## Guía rápida de integración para clientes

### 1. Obtener token JWT

```bash
curl -X POST http://localhost:8000/api/v1/auth/token \
  -H "Content-Type: application/json" \
  -d '{"usuario":"admin.acme","key":"550e8400-e29b-41d4-a716-446655440000"}'
```

### 2. Sincronizar catálogo, precios vigentes y stock por SKU

```bash
# Catálogo incremental con stock agregado
curl "http://localhost:8000/api/v1/productos?incluir_stock=true&updated_since=2026-12-01T00:00:00Z" \
  -H "Authorization: Bearer <ACCESS_TOKEN>"

# Precio vigente por SKU (con IVA y escalas de cantidad)
curl "http://localhost:8000/api/v1/listas-precios/vigentes/sku/SKU-CAMISA-M?cantidad=1" \
  -H "Authorization: Bearer <ACCESS_TOKEN>"

# Stock disponible por SKU y bodega
curl "http://localhost:8000/api/v1/inventario/stock/sku/SKU-CAMISA-M" \
  -H "Authorization: Bearer <ACCESS_TOKEN>"
```

### 3. Registrar una venta (integración propia con idempotencia)

```bash
curl -X POST http://localhost:8000/api/v1/ventas \
  -H "Authorization: Bearer <ACCESS_TOKEN>" \
  -H "Idempotency-Key: ORD-2026-00045" \
  -H "Content-Type: application/json" \
  -d '{
    "moneda_codigo": "COP",
    "estado": "PAGADA",
    "canal_origen": "TIENDA_PROPIA",
    "referencia_externa": "ORD-2026-00045",
    "cliente": {
      "tipo_identificacion": "CC",
      "numero_identificacion": "1020304050",
      "razon_social": "María Rojas",
      "email": "maria@correo.com"
    },
    "detalles": [
      {"articulo_codigo": "SKU-CAMISA-M", "cantidad": 2, "precio_unitario": 85000}
    ]
  }'
```

### 4. Conectar Shopify o WooCommerce

- **Shopify:** apunta los webhooks `orders/paid` y `orders/cancelled` (o `refunds/create`) a `POST /api/v1/ventas/integraciones/shopify` enviando `Authorization: Bearer <ACCESS_TOKEN>` y `X-Shopify-Hmac-Sha256`.
- **WooCommerce:** apunta los webhooks `order.created` y `order.updated` a `POST /api/v1/ventas/integraciones/woocommerce` enviando `Authorization: Bearer <ACCESS_TOKEN>` y `X-WC-Webhook-Signature`.

### 5. Auditar cambios de integraciones vs. plataforma interna

```bash
curl "http://localhost:8000/api/v1/auditoria?origen=WEBHOOK_SHOPIFY" \
  -H "Authorization: Bearer <ACCESS_TOKEN_ADMIN>"
```

## Futuros desarrollos (Roadmap)

### Integración del módulo CRM con la API de Facebook (Meta)
- **Objetivo:** Conectar el módulo de **CRM** con la API de **Facebook / Meta** (Meta Conversions API y Lead Ads) para registrar y sincronizar principalmente las **conversiones provenientes de Facebook**.
- **Requisitos clave a implementar:**
  - Registro exacto de la **fecha y hora de cada conversión** (`TIMESTAMPTZ` en UTC / `event_time`) en base de datos.
  - Vinculación de cada conversión con su lead (`crm_leads`), oportunidad (`crm_oportunidades`) y campaña asociada (`crm_campanas`).
  - Identificador único por evento (`event_id`) para garantizar idempotencia y deduplicación con Meta.
  - Registro en `auditoria_eventos` con origen diferenciado para trazabilidad completa frente a cambios de la plataforma interna.
