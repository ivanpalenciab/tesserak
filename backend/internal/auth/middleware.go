package auth

import (
	"context"
	"net/http"
	"strings"
	"sync"

	"github.com/gin-gonic/gin"
	"gorm.io/gorm"

	"tesserak/backend/internal/httpx"
)

const contextClaimsKey = "auth_claims"

var (
	authDBMu sync.RWMutex
	authDB   *gorm.DB

	ErrNoAutenticado          = httpx.NewError(http.StatusUnauthorized, "no_autenticado", "token de autenticación requerido o inválido")
	ErrSoloAdministrador      = httpx.NewError(http.StatusForbidden, "solo_administrador", "esta acción requiere el rol de sistema ADMINISTRADOR")
	ErrSoloAdminOSucursal     = httpx.NewError(http.StatusForbidden, "permiso_denegado", "esta acción requiere rol ADMINISTRADOR o ADMINISTRADOR_SUCURSAL")
	ErrSucursalNoAutorizada   = httpx.NewError(http.StatusForbidden, "sucursal_no_autorizada", "no tiene permisos para operar sobre una o más de las sucursales indicadas")
	ErrPermisoDenegado        = httpx.NewError(http.StatusForbidden, "permiso_denegado", "no tiene permisos para realizar esta acción con sus roles actuales")
	ErrPermisoGestorVentas    = httpx.NewError(http.StatusForbidden, "permiso_denegado", "el rol Gestor de ventas no tiene permisos para realizar esta acción")
	ErrPermisoAsesorComercial = httpx.NewError(http.StatusForbidden, "permiso_denegado", "el rol Asesor comercial no tiene permisos para realizar esta acción")
)

// ConfigureDB registra la conexión a base de datos usada por los middlewares
// de autenticación para validar en tiempo real que la empresa y el usuario
// sigan activos (cerrando automáticamente sesiones abiertas si se suspenden).
func ConfigureDB(db *gorm.DB) {
	authDBMu.Lock()
	authDB = db
	authDBMu.Unlock()
}

func validateActiveSession(ctx context.Context, claims *Claims) error {
	authDBMu.RLock()
	db := authDB
	authDBMu.RUnlock()
	if db == nil {
		return nil
	}

	var estado struct {
		EmpresaActiva bool `gorm:"column:empresa_activa"`
		UsuarioActivo bool `gorm:"column:usuario_activo"`
	}
	res := db.WithContext(ctx).
		Raw(`
			SELECT e.activo AS empresa_activa, u.activo AS usuario_activo
			FROM empresas e
			JOIN usuarios u ON u.empresa_id = e.id
			WHERE e.id = ? AND e.deleted_at IS NULL
			  AND u.id = ? AND u.deleted_at IS NULL
			LIMIT 1
		`, claims.EmpresaID, claims.Sub).
		Scan(&estado)
	if res.Error != nil {
		return res.Error
	}
	if res.RowsAffected == 0 || !estado.EmpresaActiva {
		return ErrEmpresaInactiva
	}
	if !estado.UsuarioActivo {
		return ErrUsuarioInactivo
	}
	return nil
}

// RequireAuth valida el header Authorization: Bearer <jwt> usando HS256,
// verifica que la empresa y el usuario sigan activos y almacena los claims en Gin.
func RequireAuth(jwtSecret string) gin.HandlerFunc {
	return func(c *gin.Context) {
		header := strings.TrimSpace(c.GetHeader("Authorization"))
		if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
			httpx.RespondError(c, ErrNoAutenticado)
			return
		}
		token := strings.TrimSpace(header[7:])
		if token == "" {
			httpx.RespondError(c, ErrNoAutenticado)
			return
		}

		claims, err := VerifyHS256(token, jwtSecret)
		if err != nil || claims.EmpresaID <= 0 || claims.Sub <= 0 {
			httpx.RespondError(c, ErrNoAutenticado)
			return
		}

		if err := validateActiveSession(c.Request.Context(), claims); err != nil {
			httpx.RespondError(c, err)
			return
		}

		c.Set(contextClaimsKey, claims)
		c.Next()
	}
}

// OptionalAuth verifica el JWT si el header Authorization viene presente y almacena
// los claims en el contexto sin rechazar peticiones anónimas. Si el token es válido
// pero la empresa o el usuario fueron suspendidos, rechaza la petición.
func OptionalAuth(jwtSecret string) gin.HandlerFunc {
	return func(c *gin.Context) {
		header := strings.TrimSpace(c.GetHeader("Authorization"))
		if strings.HasPrefix(strings.ToLower(header), "bearer ") {
			token := strings.TrimSpace(header[7:])
			if token != "" {
				if claims, err := VerifyHS256(token, jwtSecret); err == nil && claims.EmpresaID > 0 && claims.Sub > 0 {
					if err := validateActiveSession(c.Request.Context(), claims); err != nil {
						httpx.RespondError(c, err)
						return
					}
					c.Set(contextClaimsKey, claims)
				}
			}
		}
		c.Next()
	}
}

// RequireAdmin exige que el usuario autenticado posea el rol de sistema ADMINISTRADOR.
func RequireAdmin() gin.HandlerFunc {
	return func(c *gin.Context) {
		claims, ok := ClaimsFromContext(c)
		if !ok {
			httpx.RespondError(c, ErrNoAutenticado)
			return
		}
		if !claims.IsAdmin() {
			httpx.RespondError(c, ErrSoloAdministrador)
			return
		}
		c.Next()
	}
}

// RequireAdminOrBranchAdmin exige rol ADMINISTRADOR o ADMINISTRADOR_SUCURSAL.
func RequireAdminOrBranchAdmin() gin.HandlerFunc {
	return func(c *gin.Context) {
		claims, ok := ClaimsFromContext(c)
		if !ok {
			httpx.RespondError(c, ErrNoAutenticado)
			return
		}
		if !claims.CanManageUsers() {
			httpx.RespondError(c, ErrSoloAdminOSucursal)
			return
		}
		c.Next()
	}
}

// RequirePermission verifica una capacidad aditiva sobre los claims del usuario autenticado.
func RequirePermission(check func(*Claims) bool) gin.HandlerFunc {
	return func(c *gin.Context) {
		claims, ok := ClaimsFromContext(c)
		if ok && !check(claims) {
			httpx.RespondError(c, ErrPermisoDenegado)
			return
		}
		c.Next()
	}
}

// RejectGestorVentas impide que un usuario restringido al rol GESTOR_VENTAS
// ejecute la ruta (usado para bloqueos de módulos y eliminaciones no permitidas).
func RejectGestorVentas() gin.HandlerFunc {
	return func(c *gin.Context) {
		claims, ok := ClaimsFromContext(c)
		if ok && claims.IsOnlyGestorVentas() {
			httpx.RespondError(c, ErrPermisoGestorVentas)
			return
		}
		c.Next()
	}
}

// RejectAsesorComercial impide que un usuario restringido al rol ASESOR_COMERCIAL
// ejecute la ruta (módulos fuera de CRM/creación de ventas).
func RejectAsesorComercial() gin.HandlerFunc {
	return func(c *gin.Context) {
		claims, ok := ClaimsFromContext(c)
		if ok && claims.IsOnlyAsesorComercial() {
			httpx.RespondError(c, ErrPermisoAsesorComercial)
			return
		}
		c.Next()
	}
}

// ClaimsFromContext obtiene los claims JWT autenticados del contexto de Gin.
func ClaimsFromContext(c *gin.Context) (*Claims, bool) {
	v, ok := c.Get(contextClaimsKey)
	if !ok {
		return nil, false
	}
	claims, ok := v.(*Claims)
	return claims, ok && claims != nil
}
