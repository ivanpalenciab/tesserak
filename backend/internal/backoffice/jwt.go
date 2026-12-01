// Package backoffice implementa el Control Plane de Tesserak (admin.tesserak.com):
// autenticación separada de operadores internos, onboarding de empresas,
// activación de módulos por empresa, administración de planes del sistema y auditoría.
package backoffice

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"

	"tesserak/backend/internal/httpx"
)

const (
	ScopePlatform          = "platform"
	platformContextKey     = "platform_auth_claims"
	platformTokenTTL       = 8 * time.Hour
	RolSuperAdmin          = "SUPER_ADMIN"
)

var (
	ErrPlatformNoAutenticado    = httpx.NewError(http.StatusUnauthorized, "backoffice_no_autenticado", "token de plataforma requerido o inválido")
	ErrPlatformCredenciales     = httpx.NewError(http.StatusUnauthorized, "credenciales_invalidas", "usuario/correo o contraseña incorrectos")
	ErrPlatformUsuarioInactivo  = httpx.NewError(http.StatusForbidden, "operador_inactivo", "la cuenta de operador se encuentra suspendida")
	ErrPlatformPermisoDenegado  = httpx.NewError(http.StatusForbidden, "permiso_plataforma_denegado", "no tienes permisos suficientes para ejecutar esta acción en el backoffice")
	errTokenInvalido            = errors.New("token de plataforma inválido")
	errTokenExpirado            = errors.New("token de plataforma expirado")
)

type PlatformClaims struct {
	Sub           int64    `json:"sub"`
	UUID          string   `json:"uuid"`
	Scope         string   `json:"scope"`
	Rol           string   `json:"rol"`
	Permisos      []string `json:"permisos"`
	NombreUsuario string   `json:"nombre_usuario"`
	Email         string   `json:"email"`
	Iat           int64    `json:"iat"`
	Exp           int64    `json:"exp"`
}

func (c *PlatformClaims) HasPermiso(codigo string) bool {
	if c == nil {
		return false
	}
	if strings.EqualFold(c.Rol, RolSuperAdmin) {
		return true
	}
	for _, p := range c.Permisos {
		if strings.EqualFold(p, codigo) {
			return true
		}
	}
	return false
}

var platformJWTHeader = base64.RawURLEncoding.EncodeToString([]byte(`{"alg":"HS256","typ":"JWT"}`))

func SignPlatformJWT(claims PlatformClaims, secret string) (string, error) {
	claims.Scope = ScopePlatform
	payload, err := json.Marshal(claims)
	if err != nil {
		return "", err
	}
	encodedPayload := base64.RawURLEncoding.EncodeToString(payload)
	signingInput := platformJWTHeader + "." + encodedPayload

	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(signingInput))
	sig := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return signingInput + "." + sig, nil
}

func VerifyPlatformJWT(token, secret string) (*PlatformClaims, error) {
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return nil, errTokenInvalido
	}
	signingInput := parts[0] + "." + parts[1]
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(signingInput))
	expectedSig := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	if !hmac.Equal([]byte(parts[2]), []byte(expectedSig)) {
		return nil, errTokenInvalido
	}

	raw, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return nil, errTokenInvalido
	}
	var c PlatformClaims
	if err := json.Unmarshal(raw, &c); err != nil {
		return nil, errTokenInvalido
	}
	if c.Scope != ScopePlatform || c.Sub <= 0 {
		return nil, errTokenInvalido
	}
	if time.Now().UTC().Unix() > c.Exp {
		return nil, errTokenExpirado
	}
	return &c, nil
}

func RequirePlatformAuth(secret string) gin.HandlerFunc {
	return func(c *gin.Context) {
		header := strings.TrimSpace(c.GetHeader("Authorization"))
		if !strings.HasPrefix(strings.ToLower(header), "bearer ") {
			httpx.RespondError(c, ErrPlatformNoAutenticado)
			return
		}
		token := strings.TrimSpace(header[7:])
		if token == "" {
			httpx.RespondError(c, ErrPlatformNoAutenticado)
			return
		}
		claims, err := VerifyPlatformJWT(token, secret)
		if err != nil {
			httpx.RespondError(c, ErrPlatformNoAutenticado)
			return
		}
		c.Set(platformContextKey, claims)
		c.Next()
	}
}

func RequirePermiso(permiso string) gin.HandlerFunc {
	return func(c *gin.Context) {
		claims, ok := PlatformClaimsFromContext(c)
		if !ok {
			httpx.RespondError(c, ErrPlatformNoAutenticado)
			return
		}
		if !claims.HasPermiso(permiso) {
			httpx.RespondError(c, ErrPlatformPermisoDenegado)
			return
		}
		c.Next()
	}
}

func PlatformClaimsFromContext(c *gin.Context) (*PlatformClaims, bool) {
	v, ok := c.Get(platformContextKey)
	if !ok {
		return nil, false
	}
	claims, ok := v.(*PlatformClaims)
	return claims, ok && claims != nil
}
